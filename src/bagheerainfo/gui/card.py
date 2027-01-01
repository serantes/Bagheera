"""Information cards: the Markdown document of a tag or an entity.

A card shows, above the Markdown text, the aliases of its subject (other
names of what it stands for) and which name is the real one; they are saved
with it (see bagheerainfo.core.store and aliasui). The subject is a tag
(TagSubject) or an entity of the metadata (EntitySubject); CardWidget is the
card as a widget, embedded in Bagheera Manager, and TagInformationEditor the
card of a tag in its own window, as Bagheera Image Viewer opens it.

Classes:
    TagSubject, EntitySubject: What a card is about.
    CardWidget: A card.
    TagInformationEditor: The card of a tag, in a window.
    TagInfoSearchDialog: Choose a tag with information.
    TemplateNameDialog: Choose the name of a template.
"""

from urllib.parse import quote_plus

from PySide6.QtCore import Qt, Signal, QUrl
from PySide6.QtGui import (
    QAction, QActionGroup, QDesktopServices, QIcon, QKeySequence)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QMenu,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QStyle,
    QWidget,
)

from bagheerainfo.core.aliases import AliasError, tag_name
from bagheerainfo.core.names import clean_names

from .md_editor import MarkdownEditorWidget
from .i18n import i18nc

#: Separator of the aliases typed in the alias field of a card, for tags
#: and entities alike: entity names may contain commas ("Clarke, Arthur
#: C."), and tags cannot.
ALIAS_SEPARATOR = ";"


class TagInfoSearchDialog(QDialog):
    """Filter and select a tag that already has information."""

    def __init__(self, store, parent=None):
        super().__init__(parent)
        self.store = store
        self.setWindowTitle(i18nc("@title:window", "Find"))
        self.resize(450, 500)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(i18nc("@label", "Select a tag with information"), self))
        self.filter_edit = QLineEdit(self)
        self.filter_edit.setPlaceholderText(i18nc("@info:placeholder", "Filter tags..."))
        layout.addWidget(self.filter_edit)
        self.tag_list = QListWidget(self)
        layout.addWidget(self.tag_list)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(
            i18nc("@label", "Select")
        )
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(
            i18nc("@label", "Cancel")
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.filter_edit.textChanged.connect(self._refresh_tags)
        self.tag_list.itemDoubleClicked.connect(lambda _item: self.accept())
        self.tag_list.currentRowChanged.connect(
            lambda row: buttons.button(
                QDialogButtonBox.StandardButton.Ok
            ).setEnabled(row >= 0)
        )
        self.select_button = buttons.button(
            QDialogButtonBox.StandardButton.Ok
        )
        self._refresh_tags()

    def _refresh_tags(self):
        current = self.selected_tag()
        self.tag_list.clear()
        self.tag_list.addItems(
            self.store.tags_with_info(self.filter_edit.text())
        )
        if current:
            matches = self.tag_list.findItems(
                current, Qt.MatchFlag.MatchExactly
            )
            if matches:
                self.tag_list.setCurrentItem(matches[0])
        elif self.tag_list.count():
            self.tag_list.setCurrentRow(0)
        self.select_button.setEnabled(self.tag_list.currentRow() >= 0)

    def selected_tag(self):
        item = self.tag_list.currentItem()
        return item.text() if item else None


class TemplateNameDialog(QDialog):
    """Choose an existing template or enter a new template name."""

    def __init__(self, names, parent=None):
        super().__init__(parent)
        self.setWindowTitle(i18nc("@title:window", "Save as template"))
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(i18nc("@label", "Template name:"), self))
        self.name_combo = QComboBox(self)
        self.name_combo.setEditable(True)
        self.name_combo.addItems(names)
        layout.addWidget(self.name_combo)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(
            i18nc("@label", "Save")
        )
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(
            i18nc("@label", "Cancel")
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def template_name(self):
        return self.name_combo.currentText().strip()


class TagSubject:
    """A tag as the subject of a card.

    Attributes:
        store (TagInformationStore): Where the card and the aliases are.
        tag (str): The full tag.
    """

    def __init__(self, store, tag):
        self.store = store
        self.tag = tag
        # What the editing began with (see store.set_aliases).
        self._known_names = None

    @property
    def key(self):
        """Return what identifies the subject in the signals of the card."""
        return self.tag

    @property
    def own_name(self):
        """Return the name the subject is known by."""
        return tag_name(self.tag)

    def window_title(self):
        """Return the title of the card's window."""
        return i18nc("@title:window", "Tag Information - %1", self.tag)

    def get_aliases(self):
        """Return the stored aliases, which the editing begins with."""
        aliases = self.store.get_aliases(self.tag)
        self._known_names = aliases, self.store.get_real_name(self.tag)
        return aliases

    def get_real_name(self):
        """Return the stored real name, or None."""
        return self.store.get_real_name(self.tag)

    def set_aliases(self, aliases, real_name):
        """Store the aliases and the real name; return the stored aliases.

        Those changed elsewhere since get_aliases stay as stored.

        Raises:
            AliasError: When an alias contains a separator of tags.
        """
        self.store.set_aliases(self.tag, aliases, real_name=real_name,
                               known=self._known_names)
        return self.get_aliases()

    def alias_error_text(self):
        """Return the message shown for an invalid alias."""
        return i18nc("@info", "An alias cannot contain \"/\" or \",\": "
                     "separate the aliases with semicolons.")

    def get_info(self):
        """Return the Markdown card, or None."""
        return self.store.get_info(self.tag)

    def has_info(self):
        """Return whether the subject has a card."""
        return self.store.has_info(self.tag)

    def info_key(self):
        """Return the key of the card's document, or None."""
        return self.store.get_info_key(self.tag)

    def save_info(self, text):
        """Save the Markdown card."""
        self.store.save_info(self.tag, text)

    def delete_info(self):
        """Delete the card (the document goes if nothing else uses it)."""
        self.store.delete_tag(self.tag)

    def associate(self, source_tag):
        """Share the card of another tag."""
        self.store.associate(self.tag, source_tag)

    def delete_question(self):
        """Return the question asked before deleting the card."""
        return i18nc("@info", "Delete information associated with '%1'?",
                     self.tag)

    def extra_names(self):
        """Return more names to search the web for."""
        return []

    def summary(self):
        """Return rich text shown above the aliases (may be empty)."""
        return ""


class EntitySubject:
    """An entity of the metadata (person, group, album) as a card's subject.

    An implicit entity is stored when something is saved for it, and gets an
    identifier then: read ``entity`` after saving.

    Attributes:
        store (TagInformationStore): Where the card and the entity are.
        entity (Entity): The entity.
    """

    def __init__(self, store, entity, summary="", extra_names=()):
        """Create the subject.

        Args:
            store (TagInformationStore): The store.
            entity (Entity): The entity.
            summary (str): Rich text shown above the aliases.
            extra_names (Iterable[str]): More names to search the web for
                (the spellings found in the files).
        """
        self.store = store
        self.entity = entity
        self._summary = summary
        self._extra_names = list(extra_names)

    @property
    def key(self):
        """Return the identifier of the entity."""
        return self.entity.id

    @property
    def own_name(self):
        """Return the name of the entity."""
        return self.entity.name

    def window_title(self):
        """Return the title of the card's window."""
        return i18nc("@title:window", "Information - %1", self.entity.name)

    def get_aliases(self):
        """Return the aliases of the entity."""
        return list(self.entity.aliases)

    def get_real_name(self):
        """Return the real name of the entity, or None."""
        return self.entity.real

    def set_aliases(self, aliases, real_name):
        """Store the aliases and the real name; return the stored aliases."""
        self.entity = self.store.set_entity_aliases(
            self.entity, aliases, real_name)
        return list(self.entity.aliases)

    def alias_error_text(self):
        """Return the message shown for invalid aliases."""
        return i18nc("@info", "The aliases could not be saved.")

    def get_info(self):
        """Return the Markdown card, or None."""
        return self.store.get_entity_info(self.entity)

    def has_info(self):
        """Return whether the entity has a card."""
        return bool(self.entity.info)

    def info_key(self):
        """Return the key of the card's document, or None."""
        return self.entity.info

    def save_info(self, text):
        """Save the Markdown card, storing the entity if needed."""
        self.entity = self.store.save_entity_info(self.entity, text)

    def delete_info(self):
        """Remove the card of the entity."""
        self.entity = self.store.delete_entity_info(self.entity)

    def associate(self, source_tag):
        """Share the card of a tag."""
        self.entity = self.store.associate_entity_info(self.entity, source_tag)

    def delete_question(self):
        """Return the question asked before deleting the card."""
        return i18nc("@info", "Delete the information of '%1'?",
                     self.entity.name)

    def extra_names(self):
        """Return the real name, the imported names and the spellings."""
        return clean_names([self.entity.real or "",
                            *self.entity.imported_names(),
                            *self._extra_names])

    def set_extra_names(self, names):
        """Change the names found in the files (see extra_names)."""
        self._extra_names = list(names)

    def summary(self):
        """Return the rich text given when the subject was created."""
        return self._summary


class CardWidget(QWidget):
    """The information card of a tag or an entity.

    Signals:
        information_changed (str, bool): The card of a subject was saved or
            deleted (the key of the subject; whether it has a card now).
        aliases_changed (str): The aliases or the real name of a subject were
            saved (the key of the subject).
    """

    information_changed = Signal(str, bool)
    aliases_changed = Signal(str)

    def __init__(self, subject, store=None, parent=None):
        """Create the card.

        Args:
            subject (TagSubject | EntitySubject): What the card is about.
            store (TagInformationStore | None): The store of the templates;
                the subject's by default.
            parent (QWidget | None): The parent widget.
        """
        super().__init__(parent)
        self.subject = subject
        self.store = store or subject.store
        self.tag = subject.tag if isinstance(subject, TagSubject) else None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.toolbar = QToolBar(self)
        layout.addWidget(self.toolbar)

        self.summary_label = QLabel(self)
        self.summary_label.setTextFormat(Qt.TextFormat.RichText)
        self.summary_label.setOpenExternalLinks(True)
        self.summary_label.setWordWrap(True)
        self.summary_label.setContentsMargins(8, 4, 8, 0)
        self.summary_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextBrowserInteraction)
        layout.addWidget(self.summary_label)
        self.set_summary(subject.summary())

        # Aliases and real name, kept apart from the Markdown text.
        self._saved_aliases = subject.get_aliases()
        self._saved_real_name = subject.get_real_name()
        alias_panel = QWidget(self)
        alias_form = QFormLayout(alias_panel)
        alias_form.setContentsMargins(8, 4, 8, 4)
        self.aliases_edit = QLineEdit(self._join_aliases(self._saved_aliases),
                                      alias_panel)
        self.aliases_edit.setPlaceholderText(
            i18nc("@info:placeholder", "Other names, separated by semicolons"))
        self.aliases_edit.setClearButtonEnabled(True)
        self.real_name_combo = QComboBox(alias_panel)
        alias_form.addRow(i18nc("@label", "Aliases:"), self.aliases_edit)
        alias_form.addRow(i18nc("@label", "Real name:"), self.real_name_combo)
        layout.addWidget(alias_panel)
        self._refresh_real_name_choices(self._saved_real_name)
        self.aliases_edit.textChanged.connect(
            lambda _text: self._refresh_real_name_choices(self._current_real_name()))
        # The name looked for on the web, in Wikipedia and with the plugins.
        self._search_name = self._saved_real_name or subject.own_name

        self.editor = MarkdownEditorWidget(
            template_text=subject.get_info() or "",
            parent=self,
            show_toolbar=True,
            auto_load=True,
            capture_keys=True,
            tag=self.tag or subject.own_name,
            split_toolbars=True,
            confirm_close=False,
        )
        self.editor.toolbar.hide()
        self.editor.wikipedia_query = self._search_name
        layout.addWidget(self.editor, stretch=1)
        self._saved_text = self.editor.get_markdown_text()
        self.editor.save_action.triggered.disconnect()
        self.editor.save_action.triggered.connect(
            lambda _checked=False: self._save_tag_info()
        )

        self._create_actions()
        self._refresh_menus()

    def set_summary(self, text):
        """Show rich text above the aliases; hide the line when empty."""
        self.summary_label.setText(text or "")
        self.summary_label.setVisible(bool(text))

    def _join_aliases(self, aliases):
        return f"{ALIAS_SEPARATOR} ".join(aliases)

    def _create_actions(self):
        self.new_action = QAction(i18nc("@action:inmenu", "New"), self)
        self.new_action.setIcon(self._icon(
            "document-new", QStyle.StandardPixmap.SP_FileIcon
        ))
        self.new_action.triggered.connect(self._new_document)
        self.new_button = self._button(self.new_action)
        self.new_button.setMenu(self._new_menu())
        self.toolbar.addWidget(self.new_button)

        self.save_action = QAction(i18nc("@action:inmenu", "Save"), self)
        self.save_action.setIcon(self._icon(
            "document-save", QStyle.StandardPixmap.SP_DialogSaveButton
        ))
        self.save_action.triggered.connect(self._save_tag_info)
        self.save_button = self._button(self.save_action)
        self.save_menu = QMenu(self.save_button)
        self.save_button.setMenu(self.save_menu)
        self.save_menu.addAction(
            i18nc("@action:inmenu", "Save as template"),
            self._save_as_template,
        )
        self.toolbar.addWidget(self.save_button)

        self.delete_action = QAction(i18nc("@action:inmenu", "Delete"), self)
        self.delete_action.setIcon(self._icon(
            "edit-delete", QStyle.StandardPixmap.SP_TrashIcon
        ))
        self.delete_action.triggered.connect(self._delete_tag_info)
        self.delete_button = self._button(self.delete_action)
        self.delete_button.setMenu(self._delete_menu())
        self.toolbar.addWidget(self.delete_button)

        self.search_action = QAction(i18nc("@action:inmenu", "Find"), self)
        self.search_action.setIcon(self._icon(
            "edit-find", QStyle.StandardPixmap.SP_FileDialogContentsView
        ))
        self.search_action.triggered.connect(self._find_tag)
        self.toolbar.addAction(self.search_action)
        self.toolbar.addSeparator()

        self.edit_action = QAction(i18nc("@action:inmenu", "Edit"), self)
        self.edit_action.setIcon(self._icon(
            "document-edit", QStyle.StandardPixmap.SP_FileDialogDetailedView
        ))
        self.edit_action.setToolTip(i18nc("@info:tooltip", "Edit"))
        self.edit_action.setCheckable(True)
        self.edit_action.triggered.connect(
            lambda _checked=False: self.editor.toggle_mode()
        )
        self.editor.mode_changed.connect(self.edit_action.setChecked)
        self.toolbar.addAction(self.edit_action)
        self.toolbar.addSeparator()

        self.web_search_action = QAction(i18nc("@action:inmenu", "Web Search"), self)
        self.web_search_action.triggered.connect(
            lambda _checked=False: self._search_web("DuckDuckGo")
        )
        self.web_search_button = self._button(self.web_search_action)
        self.web_search_button.setMenu(self._web_search_menu())
        self.toolbar.addWidget(self.web_search_button)
        self.toolbar.addAction(self.editor.wikipedia_action)

    @staticmethod
    def _icon(theme_name, fallback):
        return QIcon.fromTheme(
            theme_name, QApplication.style().standardIcon(fallback)
        )

    def _button(self, action):
        button = QToolButton(self.toolbar)
        button.setDefaultAction(action)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        return button

    def _new_menu(self):
        menu = QMenu(self.new_button)
        menu.aboutToShow.connect(
            lambda: self._populate_template_menu(menu, self._load_template)
        )
        return menu

    def _delete_menu(self):
        menu = QMenu(self.delete_button)
        menu.aboutToShow.connect(
            lambda: self._populate_template_menu(menu, self._delete_template)
        )
        return menu

    def _populate_template_menu(self, menu, callback):
        menu.clear()
        templates = self.store.templates()
        if not templates:
            action = menu.addAction(i18nc("@action:inmenu", "No templates available"))
            action.setEnabled(False)
            return
        if callback == self._delete_template:
            title = menu.addAction(i18nc("@action:inmenu", "Delete template"))
            title.setEnabled(False)
            menu.addSeparator()
        for name in templates:
            action = menu.addAction(name)
            action.triggered.connect(
                lambda _checked=False, template=name: callback(template)
            )

    def _refresh_menus(self):
        self.new_button.setToolTip(i18nc("@info:tooltip", "New"))
        self.save_button.setToolTip(i18nc("@info:tooltip", "Save"))
        self.delete_button.setToolTip(i18nc("@info:tooltip", "Delete"))
        self.search_action.setToolTip(i18nc("@info:tooltip", "Find"))
        self.web_search_action.setToolTip(i18nc("@info:tooltip", "Web Search"))

    def _web_search_menu(self):
        menu = QMenu(self.web_search_button)
        menu.aboutToShow.connect(lambda: self._populate_web_search_menu(menu))
        self._populate_web_search_menu(menu)
        return menu

    def _search_names(self):
        """Return the names of the subject: its own, the typed aliases and
        the subject's other names."""
        return clean_names([self.subject.own_name, *self._alias_texts(),
                            *self.subject.extra_names()])

    def _populate_web_search_menu(self, menu):
        """List the names to search for (when there are aliases) and the engines."""
        menu.clear()
        names = self._search_names()
        if self._search_name not in names:
            self._set_search_name(names[0])
        if len(names) > 1:
            menu.addSection(i18nc("@title:menu", "Search For"))
            group = QActionGroup(menu)
            for name in names:
                action = menu.addAction(name)
                action.setCheckable(True)
                action.setChecked(name == self._search_name)
                group.addAction(action)
                action.triggered.connect(
                    lambda _checked=False, value=name: self._set_search_name(value))
            menu.addSection(i18nc("@title:menu", "Search Engine"))
        for engine in ("DuckDuckGo", "Google", "Bing", "Yahoo", "Brave", "Ecosia"):
            action = menu.addAction(engine)
            action.triggered.connect(
                lambda _checked=False, name=engine: self._search_web(name)
            )

    def _set_search_name(self, name):
        """Look for one of the names of the tag from now on."""
        self._search_name = name
        self.editor.wikipedia_query = name

    def _new_document(self):
        self.editor.set_markdown_text("")

    def _load_template(self, name):
        markdown = self.store.get_template(name)
        if markdown is not None:
            self.editor.set_markdown_text(markdown)

    def _alias_texts(self):
        """Return the aliases typed in the alias field, in order."""
        return [text.strip() for text in
                self.aliases_edit.text().split(ALIAS_SEPARATOR)
                if text.strip()]

    def _current_real_name(self):
        """Return the name chosen as the real name, or ``None``."""
        return self.real_name_combo.currentData()

    def _refresh_real_name_choices(self, selected=None):
        """Offer the subject's name and the typed aliases as the real name."""
        names = [self.subject.own_name]
        names += [alias for alias in self._alias_texts() if alias not in names]
        self.real_name_combo.blockSignals(True)
        try:
            self.real_name_combo.clear()
            self.real_name_combo.addItem(
                i18nc("@item:inlistbox real name", "Not marked"), None)
            for name in names:
                self.real_name_combo.addItem(name, name)
            position = self.real_name_combo.findData(selected) if selected else 0
            self.real_name_combo.setCurrentIndex(max(position, 0))
        finally:
            self.real_name_combo.blockSignals(False)

    def _aliases_modified(self):
        """Return whether the aliases or the real name were edited."""
        return (self._alias_texts() != self._saved_aliases
                or self._current_real_name() != self._saved_real_name)

    def _has_unsaved_changes(self):
        """Return whether the text, the aliases or the real name were edited."""
        return (self.editor.get_markdown_text() != self._saved_text
                or self._aliases_modified())

    def _save_aliases(self):
        """Store the edited aliases and real name; return False on error."""
        try:
            aliases = self.subject.set_aliases(
                self._alias_texts(), self._current_real_name())
        except (AliasError, ValueError):
            QMessageBox.warning(self, i18nc("@title:window", "Aliases"),
                                self.subject.alias_error_text())
            return False
        self._saved_aliases = aliases
        self._saved_real_name = self.subject.get_real_name()
        self.aliases_edit.setText(self._join_aliases(aliases))
        self._refresh_real_name_choices(self._saved_real_name)
        self.aliases_changed.emit(self.subject.key)
        return True

    def _save_tag_info(self):
        text = self.editor.get_markdown_text()
        aliases_modified = self._aliases_modified()
        # Editing only the aliases does not create an empty document.
        save_text = text != self._saved_text or not aliases_modified
        try:
            if aliases_modified and not self._save_aliases():
                return
            if save_text:
                self.subject.save_info(text)
        except Exception as exc:
            self._show_error(exc)
            return
        if save_text:
            self._saved_text = text
            self.information_changed.emit(self.subject.key, True)

    def _save_as_template(self):
        dialog = TemplateNameDialog(self.store.templates(), self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        name = dialog.template_name()
        if not name:
            QMessageBox.warning(
                self, i18nc("@title:window", "Save as template"),
                i18nc("@info", "Enter a template name.")
            )
            return
        if name in self.store.templates():
            if not self._confirm(
                i18nc("@label", "Save as template"),
                i18nc("@info", "Overwrite the existing template '%1'?", name),
            ):
                return
        try:
            self.store.save_template(name, self.editor.get_markdown_text())
        except Exception as exc:
            self._show_error(exc)

    def _delete_tag_info(self):
        if not self.subject.has_info():
            return
        if not self._confirm(i18nc("@label", "Delete"),
                             self.subject.delete_question()):
            return
        try:
            self.subject.delete_info()
        except Exception as exc:
            self._show_error(exc)
            return
        self.editor.set_markdown_text("")
        self._saved_text = ""
        self.information_changed.emit(self.subject.key, False)

    def _delete_template(self, name):
        if self._confirm(
            i18nc("@label", "Delete template"),
            i18nc("@info", "Delete template '%1'?", name),
        ):
            try:
                self.store.delete_template(name)
            except Exception as exc:
                self._show_error(exc)

    def _find_tag(self):
        dialog = TagInfoSearchDialog(self.store, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        source_tag = dialog.selected_tag()
        if not source_tag or source_tag == self.tag:
            return
        if not self._resolve_unsaved_changes():
            return
        if (
            self.subject.has_info()
            and self.subject.info_key()
            != self.store.get_info_key(source_tag)
        ):
            if not self._confirm(
                i18nc("@label", "Find"),
                i18nc("@info", "Replace the information currently associated with '%1'?",
                      self.tag or self.subject.own_name),
            ):
                return
        try:
            self.subject.associate(source_tag)
            self.editor.set_markdown_text(self.subject.get_info() or "")
        except Exception as exc:
            self._show_error(exc)
            return
        self._saved_text = self.editor.get_markdown_text()
        self.information_changed.emit(self.subject.key, True)

    def _resolve_unsaved_changes(self):
        if not self._has_unsaved_changes():
            return True
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(i18nc("@title:window", "Find"))
        box.setText(i18nc("@label", "There are unsaved changes. Save them before changing the association?"))
        save_button = box.addButton(
            i18nc("@label", "Save"), QMessageBox.ButtonRole.AcceptRole
        )
        discard_button = box.addButton(
            i18nc("@label", "Discard"), QMessageBox.ButtonRole.DestructiveRole
        )
        box.addButton(i18nc("@label", "Cancel"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(save_button)
        box.exec()
        clicked = box.clickedButton()
        if clicked is save_button:
            self._save_tag_info()
            return not self._has_unsaved_changes()
        return clicked is discard_button

    def _search_web(self, engine="DuckDuckGo"):
        query = self._search_name or self.subject.own_name
        encoded_query = quote_plus(query)
        search_urls = {
            "DuckDuckGo": f"https://duckduckgo.com/?q={encoded_query}",
            "Google": f"https://www.google.com/search?q={encoded_query}",
            "Bing": f"https://www.bing.com/search?q={encoded_query}",
            "Yahoo": f"https://search.yahoo.com/search?p={encoded_query}",
            "Brave": f"https://search.brave.com/search?q={encoded_query}",
            "Ecosia": f"https://www.ecosia.org/search?q={encoded_query}",
        }
        try:
            url = QUrl(search_urls[engine])
        except KeyError:
            raise ValueError(f"Unsupported web search engine: {engine}") from None
        if not QDesktopServices.openUrl(url):
            QMessageBox.warning(
                self, i18nc("@title:window", "Error"), i18nc("@info", "Could not open the web browser.")
            )

    def _confirm(self, title, text):
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(title)
        box.setText(text)
        yes_button = box.addButton(
            i18nc("@label", "Yes"), QMessageBox.ButtonRole.AcceptRole
        )
        box.addButton(i18nc("@label", "No"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(box.buttons()[-1])
        box.exec()
        return box.clickedButton() is yes_button

    def _show_error(self, error):
        QMessageBox.critical(self, i18nc("@title:window", "Error"), str(error))

    def has_unsaved_changes(self):
        """Return whether the text, the aliases or the real name were edited."""
        return self._has_unsaved_changes()

    def maybe_save(self, title=None, text=None):
        """Ask what to do with the unsaved changes, if there are any.

        Args:
            title (str | None): Title of the question; the subject's window
                title by default.
            text (str | None): The question.

        Returns:
            bool: True when the changes were saved or discarded (or there
            were none); False when the user cancelled, or saving failed.
        """
        if not self._has_unsaved_changes():
            return True
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(title or self.subject.window_title())
        box.setText(text or i18nc(
            "@info", "The tag information has unsaved changes. Save before closing?"))
        save_button = box.addButton(
            i18nc("@label", "Save"), QMessageBox.ButtonRole.AcceptRole
        )
        discard_button = box.addButton(
            i18nc("@label", "Discard"),
            QMessageBox.ButtonRole.DestructiveRole,
        )
        box.addButton(i18nc("@label", "Cancel"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(save_button)
        box.exec()
        clicked = box.clickedButton()
        if clicked is save_button:
            self._save_tag_info()
            return not self._has_unsaved_changes()
        return clicked is discard_button


class TagInformationEditor(CardWidget):
    """The card of a tag in its own window, as the viewer opens it.

    Signals:
        information_changed (str, bool): The information of a tag was saved
            or deleted; whether it has information now.
        aliases_changed (str): The aliases or the real name of a tag were
            saved.
    """

    def __init__(self, tag, store, parent=None):
        super().__init__(TagSubject(store, tag), store, parent)
        self.setWindowFlag(Qt.WindowType.Dialog)
        self.setWindowTitle(self.subject.window_title())
        self.resize(800, 600)
        self.escape_action = QAction(self.editor)
        self.escape_action.setShortcut(QKeySequence(Qt.Key.Key_Escape))
        self.escape_action.setShortcutContext(
            Qt.ShortcutContext.WidgetWithChildrenShortcut
        )
        self.escape_action.triggered.connect(self.close)
        self.editor.addAction(self.escape_action)

    def closeEvent(self, event):
        if self.maybe_save():
            event.accept()
        else:
            event.ignore()
