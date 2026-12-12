"""
The rows of the entity sections of Bagheera Manager.

Each section (Persons, Authors, Musicians, Albums) is a tree: a row per
entity with its numbers of files (in Authors, also by kind of file: audios,
documents and videos), and below it its other names (aliases,
spellings found in the files, names imported from Wikidata and linked
tags). The rows are built from a Catalog (see bagheerainfo.core.catalog).

Persons also has a row per person tag linked to nobody, shown only by
its "unlinked person tags" filter: the people only found in tags.

Classes:
    Section: What a section shows.
    TagRow: A person tag linked to nobody.
    SectionFilterProxy: Filter by name, kind and suggestions.

Functions:
    sections: The entity sections.
    leaf_tags: The tags below some roots with no tags below them.
    tag_person_name: The name of the person of a tag.
    unlinked_person_tags: The person tags linked to nobody.
    build_model: The model of a section.
"""
from dataclasses import dataclass

from PySide6.QtCore import QSortFilterProxyModel, Qt
from PySide6.QtGui import QStandardItem, QStandardItemModel

from bagheerainfo.core.aliases import tag_name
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
#: Kind of the entity ("person", "group", "organization" or ""), or
#: UNLINKED_TAG_KIND for the rows of the tags linked to nobody.
KIND_ROLE = Qt.UserRole + 107
#: The tag of a row of a tag linked to nobody.
TAG_ROLE = Qt.UserRole + 108

#: Kind of the rows of the person tags linked to nobody.
UNLINKED_TAG_KIND = "unlinked-tag"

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
        by_kind (bool): Its files are also counted by kind (audios,
            documents, videos).
    """

    key: str
    roles: tuple
    include_tags: bool = False
    by_kind: bool = False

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


@dataclass(frozen=True)
class TagRow:
    """A person tag linked to nobody.

    Attributes:
        tag (str): The full tag.
        name (str): The name of its person (see tag_person_name).
        count (int): Its number of files.
    """

    tag: str
    name: str
    count: int = 0


def sections():
    """Return the entity sections, in the order of their tabs."""
    return [
        Section("persons", PERSON_ROLES, include_tags=True),
        Section("authors", AUTHOR_ROLES, by_kind=True),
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


def leaf_tags(tags, roots=None):
    """Return the tags with no tags below them, below some roots.

    The roots themselves are not returned: a tag of a person is below the
    root of the people (``People/Clarke``), and the tags with tags below
    them are groups (``People/Family``).

    Args:
        tags (Iterable[str]): The full tags.
        roots (Iterable[str] | None): Only the tags below these roots; all
            when None.

    Returns:
        list[str]: The tags, sorted ignoring case.
    """
    tags = set(tags)
    roots = None if roots is None else set(roots)
    parents = set()
    for tag in tags:
        levels = tag.split("/")
        for depth in range(1, len(levels)):
            parents.add("/".join(levels[:depth]))
    return sorted((tag for tag in tags
                   if "/" in tag and tag not in parents
                   and (roots is None or tag.split("/", 1)[0] in roots)),
                  key=lambda tag: (tag.casefold(), tag))


def tag_person_name(tag, alias_index=None):
    """Return the name of the person of a tag.

    It is the real name marked for the tag, or its last level.
    """
    real_name = alias_index.real_name(tag) if alias_index else None
    return real_name or tag_name(tag)


def unlinked_person_tags(catalog, tags, roots, alias_index=None):
    """Return the person tags linked to nobody.

    Args:
        catalog (Catalog): The entities and the harvest (for the numbers of
            files of the tags).
        tags (Iterable[str]): The known tags.
        roots (Iterable[str]): The roots of the tags of people.
        alias_index (AliasIndex | None): The aliases of the tags.

    Returns:
        list[TagRow]: The leaf tags below the roots not linked to an entity.
    """
    files = catalog.harvest.tags if catalog.harvest is not None else {}
    return [TagRow(tag, tag_person_name(tag, alias_index),
                   len(files.get(tag, ())))
            for tag in leaf_tags(tags, roots)
            if not catalog.index.entities_for_tag(tag)]


# The views do not edit: the items are left editable, which is cheaper
# than changing their flags one by one.


def _count_item(count, tooltip=""):
    item = QStandardItem(str(count) if count else NO_FILES)
    item.setData(count, SORT_ROLE)
    item.setTextAlignment(_COUNT_ALIGNMENT)
    if tooltip:
        item.setToolTip(tooltip)
    return item


def _largest_first(model, columns):
    """Sort some columns from the largest count on their first click."""
    for column in columns:
        model.horizontalHeaderItem(column).setData(Qt.DescendingOrder,
                                                   Qt.InitialSortOrderRole)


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
                          "; ".join(row.entity.name for row in suggestion)))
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
            for tag, files in sorted(row.tag_files.items()):
                rows.append(_name_row(entity.id, tag, "tag", columns,
                                      len(files)))
    return rows


# Kinds of file of the columns of a section by kind (see
# bagheerainfo.core.catalog.FILE_KINDS), in their order.
_KIND_COLUMNS = ("audio", "document", "video")


def kind_column_title(kind):
    """Return the translated title of the column of a kind of file."""
    return {
        "audio": i18nc("@title:column files of this kind", "Audio"),
        "document": i18nc("@title:column files of this kind", "Documents"),
        "video": i18nc("@title:column files of this kind", "Videos"),
        "other": i18nc("@title:column files of this kind", "Others"),
    }[kind]


def _person_columns(section, rows, kind_counts=None):
    """Return the columns of a person section: title and property group.

    A column of a kind of file has ("kind", kind) as its group. "tags" is
    the files of the linked tags, and "total" those and the credited ones.
    """
    if section.key == "persons":
        return [(i18nc("@title:column", "Name"), None),
                (i18nc("@title:column files with the person as author", "As author"), AUTHOR_ROLES),
                (i18nc("@title:column files with the person as musician", "As musician"), MUSIC_ROLES),
                (i18nc("@title:column files with a tag of the person", "Tagged"), "tags"),
                (i18nc("@title:column", "Total files"), "total")]
    columns = [(i18nc("@title:column", "Name"), None)]
    if len(section.roles) > 1:
        used = [role for role in section.roles
                if any(row.role_files.get(role) for row in rows)]
        columns += [(role_title(role), (role,)) for role in used]
    if section.by_kind:
        # Only the kinds with files: a column of zeros cannot be sorted.
        kinds = [kind for kind in (*_KIND_COLUMNS, "other")
                 if any(counts[kind] for counts in kind_counts.values())]
        columns += [(kind_column_title(kind), ("kind", kind)) for kind in kinds]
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


def build_model(catalog, section, parent=None, tag_rows=()):
    """Return the model of an entity section.

    Args:
        catalog (Catalog): The names harvest joined with the entities.
        section (Section): The section.
        parent (QObject | None): Parent of the model.
        tag_rows (Iterable[TagRow]): Person tags linked to nobody, shown
            after the entities (Persons only).

    Returns:
        QStandardItemModel: One row per entity, with its name rows.
    """
    model = QStandardItemModel(parent)
    if section.is_albums:
        _fill_albums(model, catalog)
        return model
    rows = section_rows(catalog, section)
    kind_counts = ({row.entity.id: catalog.kind_counts(row.files(section.roles))
                    for row in rows} if section.by_kind else None)
    columns = _person_columns(section, rows, kind_counts)
    model.setHorizontalHeaderLabels([title for title, _roles in columns])
    _largest_first(model, range(1, len(columns)))
    root = model.invisibleRootItem()
    titles = {role: role_title(role) for role in PERSON_ROLES}
    tagged_title = i18nc("@title:column files with a tag of the person", "Tagged")
    kinds = {kind: kind_title(kind)
             for kind in ("", "person", "group", "organization")}
    for row in rows:
        entity = row.entity
        names = [*catalog.index.person_names(entity), *row.spellings]
        suggestion = catalog.suggestions(row)
        first = _entity_item(entity, names, suggestion, kinds)
        cells = [first]
        for _title, roles in columns[1:]:
            if isinstance(roles, tuple) and roles[0] == "kind":
                cells.append(_count_item(kind_counts[entity.id][roles[1]]))
            elif roles == "tags":
                cells.append(_count_item(row.tag_count(), "\n".join(
                    f"{tag}: {len(files)}" for tag, files in
                    sorted(row.tag_files.items()))))
            elif roles == "total":
                tips = [_role_tooltip(row, PERSON_ROLES, titles)]
                if row.tag_files:
                    tips.append(f"{tagged_title}: {row.tag_count()}")
                cells.append(_count_item(row.total_count(),
                                         "\n".join(filter(None, tips))))
            else:
                cells.append(_count_item(row.count(list(roles)),
                                         _role_tooltip(row, roles, titles)))
        for child in _children(entity, row, columns, section.include_tags):
            first.appendRow(child)
        root.appendRow(cells)
    if section.key == "persons":
        for tag_row in tag_rows:
            root.appendRow(_tag_cells(tag_row, catalog, len(columns)))
    return model


def _tag_cells(tag_row, catalog, column_count):
    """Return the cells of the row of a tag linked to nobody."""
    item = _text_item(tag_row.tag)
    item.setData(tag_row.tag, TAG_ROLE)
    item.setData(UNLINKED_TAG_KIND, KIND_ROLE)
    item.setData(" ".join(name_key(name) for name in
                          (tag_row.name, *tag_row.tag.split("/"))), FILTER_ROLE)
    tips = [tag_row.tag, i18nc("@info:tooltip", "Tag linked to nobody"),
            i18nc("@info:tooltip", "Name of its person: %1", tag_row.name)]
    found = catalog.find_persons(tag_row.name)
    if found:
        item.setData(True, SUGGESTION_ROLE)
        item.setText(f"{tag_row.tag} {SUGGESTION_MARK}")
        tips.append(i18nc("@info:tooltip", "Maybe the same as: %1",
                          "; ".join(row.entity.name for row in found)))
    item.setToolTip("\n".join(tips))
    cells = [item]
    for _column in range(1, column_count - 2):
        cells.append(_count_item(0))
    cells.append(_count_item(tag_row.count))  # Tagged
    cells.append(_count_item(tag_row.count))  # Total files
    return cells


def _fill_albums(model, catalog):
    columns = [i18nc("@title:column", "Album"),
               i18nc("@title:column", "Album artist"),
               i18nc("@title:column", "Year"),
               i18nc("@title:column", "Tracks")]
    model.setHorizontalHeaderLabels(columns)
    _largest_first(model, (len(columns) - 1,))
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
        """Accept the entity rows that pass the filters, and their names.

        The rows of the tags linked to nobody are only shown when their
        kind (UNLINKED_TAG_KIND) is asked for.
        """
        if source_parent.isValid():
            return True
        index = self.sourceModel().index(source_row, 0, source_parent)
        kind = index.data(KIND_ROLE) or ""
        if self._kinds is None:
            if kind == UNLINKED_TAG_KIND:
                return False
        elif kind not in self._kinds:
            return False
        if self._suggestions_only and not index.data(SUGGESTION_ROLE):
            return False
        if self._needle:
            return self._needle in (index.data(FILTER_ROLE) or "")
        return True
