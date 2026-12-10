"""
The rows of the entity sections of Bagheera Manager.

Each section (Persons, Authors, Musicians, Albums) is a tree: a row per
entity with its numbers of files, and below it its other names (aliases,
spellings found in the files, names imported from Wikidata and linked
tags). The rows are built from a Catalog (see bagheerainfo.core.catalog).

Classes:
    Section: What a section shows.
    SectionFilterProxy: Filter by name, kind and suggestions.

Functions:
    sections: The entity sections.
    build_model: The model of a section.
"""
from dataclasses import dataclass

from PySide6.QtCore import QSortFilterProxyModel, Qt
from PySide6.QtGui import QStandardItem, QStandardItemModel

from bagheerainfo.core.names import (
    AUTHOR_ROLES, MUSIC_ROLES, PERSON_ROLES, name_key)
from bagheerainfo.gui.aliasui import alias_brush, style_alias_font
from bagheerainfo.gui.roles import ALIAS_OF_ROLE, REAL_NAME_ROLE

from .i18n import i18nc

#: Identifier of the entity, on the first column of its row.
ENTITY_ROLE = Qt.UserRole + 101
#: The name of a name row (below an entity).
NAME_ROLE = Qt.UserRole + 102
#: What a name row is: "alias", "imported", "spelling", "title" or "tag".
NAME_KIND_ROLE = Qt.UserRole + 103
#: Sort key of a cell.
SORT_ROLE = Qt.UserRole + 104
#: Comparison forms of every name of an entity, for the filter.
FILTER_ROLE = Qt.UserRole + 105
#: The entity row has suggestions (possible duplicates).
SUGGESTION_ROLE = Qt.UserRole + 106
#: Kind of the entity ("person", "group", "organization" or "").
KIND_ROLE = Qt.UserRole + 107

SUGGESTION_MARK = "💡"
NO_FILES = "–"
_COUNT_ALIGNMENT = Qt.AlignRight | Qt.AlignVCenter


@dataclass(frozen=True)
class Section:
    """What an entity section shows.

    Attributes:
        key (str): Identifier ("persons", "authors", "musicians", "albums").
        roles (tuple[str, ...]): Properties of its entities.
        include_tags (bool): Its searches include the linked tags.
    """

    key: str
    roles: tuple
    include_tags: bool = False

    @property
    def is_albums(self):
        """Return whether it is the section of the albums."""
        return self.key == "albums"

    def title(self):
        """Return the translated title of the section's tab."""
        return {
            "persons": i18nc("@title:tab", "Persons"),
            "authors": i18nc("@title:tab", "Authors"),
            "musicians": i18nc("@title:tab", "Musicians"),
            "albums": i18nc("@title:tab", "Albums"),
        }[self.key]


def sections():
    """Return the entity sections, in the order of their tabs."""
    return [
        Section("persons", PERSON_ROLES, include_tags=True),
        Section("authors", AUTHOR_ROLES),
        Section("musicians", MUSIC_ROLES),
        Section("albums", ()),
    ]


def role_title(role):
    """Return the translated name of a property, for column titles."""
    return {
        "Author": i18nc("@title:column", "Author"),
        "Artist": i18nc("@title:column", "Artist"),
        "AlbumArtist": i18nc("@title:column", "Album artist"),
        "Composer": i18nc("@title:column", "Composer"),
        "Lyricist": i18nc("@title:column", "Lyricist"),
        "Performer": i18nc("@title:column", "Performer"),
        "Ensemble": i18nc("@title:column", "Ensemble"),
        "Arranger": i18nc("@title:column", "Arranger"),
        "Conductor": i18nc("@title:column", "Conductor"),
    }.get(role, role)


def kind_title(kind):
    """Return the translated name of a kind of entity."""
    return {
        "person": i18nc("@item kind of entity", "person"),
        "group": i18nc("@item kind of entity", "group"),
        "organization": i18nc("@item kind of entity", "organization"),
        "album": i18nc("@item kind of entity", "album"),
    }.get(kind, i18nc("@item kind of entity", "no kind"))


# The views do not edit: the items are left editable, which is cheaper
# than changing their flags one by one.


def _count_item(count, tooltip=""):
    item = QStandardItem(str(count) if count else NO_FILES)
    item.setData(count, SORT_ROLE)
    item.setTextAlignment(_COUNT_ALIGNMENT)
    if tooltip:
        item.setToolTip(tooltip)
    return item


def _text_item(text, sort=None):
    item = QStandardItem(text or "")
    item.setData((sort if sort is not None else text or "").casefold(),
                 SORT_ROLE)
    return item


def _name_row(entity_id, name, kind, columns, count=0, real=False):
    """Return the cells of a name row below an entity."""
    item = _text_item(name)
    item.setData(name, NAME_ROLE)
    item.setData(kind, NAME_KIND_ROLE)
    if kind in ("alias", "imported", "title"):
        item.setData(entity_id, ALIAS_OF_ROLE)
        item.setFont(style_alias_font(item.font()))
        item.setForeground(alias_brush())
    if kind == "tag":
        item.setToolTip(i18nc("@info:tooltip", "Linked tag"))
    if real:
        item.setData(True, REAL_NAME_ROLE)
    cells = [item]
    for _column in columns[1:-1]:
        cells.append(_text_item(""))
    cells.append(_count_item(count) if count else _text_item(""))
    return cells


def _entity_item(entity, names, suggestion, kinds):
    text = entity.name
    item = _text_item(text)
    item.setData(entity.id, ENTITY_ROLE)
    item.setData(entity.kind or "", KIND_ROLE)
    item.setData(bool(suggestion), SUGGESTION_ROLE)
    item.setData(" ".join(name_key(name) for name in names), FILTER_ROLE)
    if entity.real and name_key(entity.real) == name_key(entity.name):
        item.setData(True, REAL_NAME_ROLE)
    font = item.font()
    font.setUnderline(bool(entity.info))
    item.setFont(font)
    tips = [entity.name, kinds.get(entity.kind) or kind_title(entity.kind)]
    if entity.description:
        tips.append(entity.description)
    if suggestion:
        tips.append(i18nc("@info:tooltip", "Maybe the same as: %1",
                          ", ".join(row.entity.name for row in suggestion)))
        item.setText(f"{text} {SUGGESTION_MARK}")
    item.setToolTip("\n".join(tips))
    return item


def _children(entity, row, columns, include_tags):
    """Return the name rows of an entity row."""
    rows = []
    real = entity.real
    for alias in entity.aliases:
        rows.append(_name_row(entity.id, alias, "alias", columns,
                              real=real == alias))
    for name in entity.imported_names():
        rows.append(_name_row(entity.id, name, "imported", columns,
                              real=real == name))
    if row is not None:
        for name, count in row.spelling_counts():
            if name != entity.name and name not in entity.aliases:
                rows.append(_name_row(entity.id, name, "spelling", columns,
                                      count, real=real == name))
        if include_tags:
            for tag, count in sorted(row.tag_files.items()):
                rows.append(_name_row(entity.id, tag, "tag", columns, count))
    return rows


def _person_columns(section, rows):
    """Return the columns of a person section: title and property group."""
    if section.key == "persons":
        return [(i18nc("@title:column", "Name"), None),
                (i18nc("@title:column", "Authors"), AUTHOR_ROLES),
                (i18nc("@title:column", "Musicians"), MUSIC_ROLES),
                (i18nc("@title:column", "Tags"), "tags"),
                (i18nc("@title:column", "Files"), PERSON_ROLES)]
    columns = [(i18nc("@title:column", "Name"), None)]
    if len(section.roles) > 1:
        used = [role for role in section.roles
                if any(row.role_files.get(role) for row in rows)]
        columns += [(role_title(role), (role,)) for role in used]
    columns.append((i18nc("@title:column", "Files"), section.roles))
    return columns


def _role_tooltip(row, roles, titles):
    """Return the files of each property, for a column of several."""
    if len(roles) < 2:
        return ""
    parts = [f"{titles[role]}: {len(row.role_files[role])}"
             for role in roles if row.role_files.get(role)]
    return "\n".join(parts)


def section_rows(catalog, section):
    """Return the rows of the entities a person section shows."""
    if section.key == "persons":
        return [row for row in catalog.persons.values()
                if row.count(PERSON_ROLES) or row.tag_files
                or row.entity.stored]
    return [row for row in catalog.persons.values()
            if any(row.role_files.get(role) for role in section.roles)]


def build_model(catalog, section, parent=None):
    """Return the model of an entity section.

    Args:
        catalog (Catalog): The names harvest joined with the entities.
        section (Section): The section.
        parent (QObject | None): Parent of the model.

    Returns:
        QStandardItemModel: One row per entity, with its name rows.
    """
    model = QStandardItemModel(parent)
    if section.is_albums:
        _fill_albums(model, catalog)
        return model
    rows = section_rows(catalog, section)
    columns = _person_columns(section, rows)
    model.setHorizontalHeaderLabels([title for title, _roles in columns])
    root = model.invisibleRootItem()
    titles = {role: role_title(role) for role in PERSON_ROLES}
    kinds = {kind: kind_title(kind)
             for kind in ("", "person", "group", "organization")}
    for row in rows:
        entity = row.entity
        names = [*catalog.index.person_names(entity), *row.spellings]
        suggestion = catalog.suggestions(row)
        first = _entity_item(entity, names, suggestion, kinds)
        cells = [first]
        for _title, roles in columns[1:]:
            if roles == "tags":
                cells.append(_count_item(row.tag_count(), "\n".join(
                    f"{tag}: {count}" for tag, count in
                    sorted(row.tag_files.items()))))
            else:
                cells.append(_count_item(row.count(list(roles)),
                                         _role_tooltip(row, roles, titles)))
        for child in _children(entity, row, columns, section.include_tags):
            first.appendRow(child)
        root.appendRow(cells)
    return model


def _fill_albums(model, catalog):
    columns = [i18nc("@title:column", "Album"),
               i18nc("@title:column", "Album artist"),
               i18nc("@title:column", "Year"),
               i18nc("@title:column", "Tracks")]
    model.setHorizontalHeaderLabels(columns)
    root = model.invisibleRootItem()
    kinds = {kind: kind_title(kind) for kind in ("", "album")}
    for row in catalog.albums.values():
        if not row.files and not row.entity.stored:
            continue
        entity = row.entity
        names = [*entity.names(), *row.titles]
        first = _entity_item(entity, names, None, kinds)
        artist = row.artist or ""
        if not artist and row.folder:
            artist_item = _text_item(row.folder.rpartition("/")[2] or row.folder)
            artist_item.setToolTip(row.folder)
            artist_item.setForeground(alias_brush())
        else:
            artist_item = _text_item(artist)
        cells = [first, artist_item, _text_item(row.year or ""),
                 _count_item(len(row.files))]
        for alias in entity.aliases:
            first.appendRow(_name_row(entity.id, alias, "alias", columns))
        for title, count in sorted(row.titles.items(),
                                   key=lambda item: -item[1]):
            if title != entity.name:
                first.appendRow(_name_row(entity.id, title, "title", columns,
                                          count))
        root.appendRow(cells)


class SectionFilterProxy(QSortFilterProxyModel):
    """Filter of a section: by name, by kind and by suggestions.

    Only the entity rows are filtered; their name rows follow them. The
    names are compared by name_key, so case, accents and letters like "ł"
    are ignored.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._needle = ""
        self._kinds = None
        self._suggestions_only = False
        self.setSortRole(SORT_ROLE)
        self.setSortCaseSensitivity(Qt.CaseInsensitive)

    def _changed(self, apply):
        if hasattr(self, "beginFilterChange"):  # Qt 6.10 and later
            self.beginFilterChange()
            apply()
            self.endFilterChange()
        else:
            apply()
            self.invalidateFilter()

    def set_text(self, text):
        """Show the entities with a name containing a text."""
        def apply():
            self._needle = name_key(text or "")
        self._changed(apply)

    def set_kinds(self, kinds):
        """Show only the entities of some kinds (all with None)."""
        def apply():
            self._kinds = None if kinds is None else frozenset(kinds)
        self._changed(apply)

    def set_suggestions_only(self, enabled):
        """Show only the entities with suggestions."""
        def apply():
            self._suggestions_only = bool(enabled)
        self._changed(apply)

    def filterAcceptsRow(self, source_row, source_parent):
        """Accept the entity rows that pass the filters, and their names."""
        if source_parent.isValid():
            return True
        index = self.sourceModel().index(source_row, 0, source_parent)
        if self._kinds is not None and \
                (index.data(KIND_ROLE) or "") not in self._kinds:
            return False
        if self._suggestions_only and not index.data(SUGGESTION_ROLE):
            return False
        if self._needle:
            return self._needle in (index.data(FILTER_ROLE) or "")
        return True
