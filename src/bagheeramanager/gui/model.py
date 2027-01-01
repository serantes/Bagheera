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
    EntityModel: The tree of a section.
    SectionFilterProxy: Filter by name, kind and suggestions.

Functions:
    sections: The entity sections.
    leaf_tags: The tags below some roots with no tags below them.
    tag_person_name: The name of the person of a tag.
    unlinked_person_tags: The person tags linked to nobody.
    build_model: The model of a section.
"""
from dataclasses import dataclass

from PySide6.QtCore import (
    QAbstractItemModel, QModelIndex, QSortFilterProxyModel, Qt)
from PySide6.QtGui import QFont

from bagheerainfo.core.aliases import tag_name
from bagheerainfo.core.names import (
    AUTHOR_ROLES, MUSIC_ROLES, PERSON_ROLES, clean_names, name_key)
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


class _Row:
    """A row of the tree; its cells are made when they are asked for.

    Most rows are never seen: only what sorts them is read for all.

    Attributes:
        id (int): Its position in the original order, from 1.
        position (int): Its position now (see EntityModel.sort).
    """

    def __init__(self):
        self.id = 0
        self.position = 0
        self._children = None

    def children(self):
        """Return the rows below, in their original order."""
        if self._children is None:
            self._children = self._make_children()
            for position, child in enumerate(self._children):
                child.id = position + 1
                child.position = position
        return self._children

    def _make_children(self):
        return []

    def sort_key(self, column):
        """Return what a column is sorted by: a number or a text."""
        value = self.value(column)
        return value.casefold() if isinstance(value, str) else value

    def value(self, column):
        """Return the number of files or the text of a cell."""
        raise NotImplementedError

    def text(self, column):
        """Return the text shown in a cell."""
        value = self.value(column)
        if isinstance(value, str):
            return value
        return str(value) if value else NO_FILES

    def tooltip(self, column):
        """Return the tooltip of a cell, or an empty text."""
        return ""

    def font(self, column):
        """Return the font of a cell, or None for the usual one."""
        return None

    def foreground(self, column):
        """Return the brush of the text of a cell, or None."""
        return None

    def role(self, role):
        """Return the data of the row for one of the roles of this module."""
        return None


class _NameRow(_Row):
    """A name of an entity, below its row."""

    def __init__(self, entity_id, name, kind, last_column, count=0,
                 real=False):
        super().__init__()
        self.entity_id = entity_id
        self.name = name
        self.kind = kind
        self.last_column = last_column
        self.count = count
        self.real = real
        self.is_alias = kind in ("alias", "imported", "title")

    def value(self, column):
        if column == 0:
            return self.name
        return self.count if column == self.last_column else ""

    def text(self, column):
        return str(self.value(column) or "")

    def tooltip(self, column):
        if column == 0 and self.kind == "tag":
            return i18nc("@info:tooltip", "Linked tag")
        return ""

    def font(self, column):
        return style_alias_font(QFont()) \
            if self.is_alias and column == 0 else None

    def foreground(self, column):
        return alias_brush() if self.is_alias and column == 0 else None

    def role(self, role):
        if role == NAME_ROLE:
            return self.name
        if role == NAME_KIND_ROLE:
            return self.kind
        if role == ALIAS_OF_ROLE:
            return self.entity_id if self.is_alias else None
        if role == REAL_NAME_ROLE:
            return self.real or None
        return None


class _EntityRow(_Row):
    """The row of an entity, with what every section shows of it."""

    def __init__(self, entity):
        super().__init__()
        self.entity = entity
        self._filter_text = None

    @property
    def key(self):
        """Return what identifies the row (see sections.Selected.key)."""
        return self.entity.id

    def names(self):
        """Return every name that the filter looks for."""
        raise NotImplementedError

    def suggestions(self):
        """Return the rows of the entities that may be the same."""
        return ()

    def sort_key(self, column):
        return self.entity.name.casefold() if column == 0 \
            else super().sort_key(column)

    def filter_text(self):
        """Return the comparison forms of the names, joined."""
        if self._filter_text is None:
            self._filter_text = " ".join(map(name_key, self.names()))
        return self._filter_text

    def name_text(self):
        """Return the text of the first column."""
        name = self.entity.name
        return f"{name} {SUGGESTION_MARK}" if self.suggestions() else name

    def name_tooltip(self):
        """Return the tooltip of the first column."""
        entity = self.entity
        tips = [entity.name, kind_title(entity.kind)]
        if entity.description:
            tips.append(entity.description)
        found = self.suggestions()
        if found:
            tips.append(_same_as(found))
        return "\n".join(tips)

    def font(self, column):
        if column or not self.entity.info:
            return None
        font = QFont()
        font.setUnderline(True)
        return font

    def role(self, role):
        entity = self.entity
        if role == ENTITY_ROLE:
            return entity.id
        if role == KIND_ROLE:
            return entity.kind or ""
        if role == SUGGESTION_ROLE:
            return bool(self.suggestions())
        if role == FILTER_ROLE:
            return self.filter_text()
        if role == REAL_NAME_ROLE:
            return (entity.real is not None
                    and name_key(entity.real) == name_key(entity.name)) or None
        return None


def _same_as(rows):
    return i18nc("@info:tooltip", "Maybe the same as: %1",
                 "; ".join(row.entity.name for row in rows))


class _PersonRow(_EntityRow):
    """A person, group or organization of a person section."""

    def __init__(self, row, context):
        super().__init__(row.entity)
        self.row = row
        self.context = context
        self._suggestions = None

    def names(self):
        return [*self.context.catalog.index.person_names(self.entity),
                *self.row.spellings]

    def suggestions(self):
        if self._suggestions is None:
            self._suggestions = self.context.catalog.suggestions(self.row)
        return self._suggestions

    def value(self, column):
        if column == 0:
            return self.name_text()
        roles = self.context.columns[column][1]
        if isinstance(roles, tuple) and roles[0] == "kind":
            return self.context.kind_counts[self.entity.id][roles[1]]
        if roles == "tags":
            return self.row.tag_count()
        if roles == "total":
            return self.row.total_count()
        return self.row.count(list(roles))

    def tooltip(self, column):
        if column == 0:
            return self.name_tooltip()
        row = self.row
        roles = self.context.columns[column][1]
        if isinstance(roles, tuple) and roles[0] == "kind":
            return ""
        if roles == "tags":
            return "\n".join(f"{tag}: {len(files)}" for tag, files
                             in sorted(row.tag_files.items()))
        if roles == "total":
            tips = [_role_tooltip(row, PERSON_ROLES)]
            if row.tag_files:
                title = i18nc("@title:column files with a tag of the person",
                              "Tagged")
                tips.append(f"{title}: {row.tag_count()}")
            return "\n".join(filter(None, tips))
        return _role_tooltip(row, roles)

    def _make_children(self):
        entity = self.entity
        real = entity.real
        last = len(self.context.columns) - 1
        names = [(name, "alias", 0) for name in entity.aliases]
        names += [(name, "imported", 0) for name in clean_names(
            entity.imported_names(), exclude=entity.aliases)]
        names += [(name, "spelling", count)
                  for name, count in self.row.spelling_counts()
                  if name != entity.name and name not in entity.aliases]
        rows = [_NameRow(entity.id, name, kind, last, count, real == name)
                for name, kind, count in names]
        if self.context.section.include_tags:
            rows += [_NameRow(entity.id, tag, "tag", last, len(files))
                     for tag, files in sorted(self.row.tag_files.items())]
        return rows


class _AlbumRow(_EntityRow):
    """An album: its title, its artist, its year and its tracks."""

    def __init__(self, row):
        super().__init__(row.entity)
        self.row = row
        # The folder stands for the artist of an album without it.
        self.by_folder = bool(not row.artist and row.folder)

    def names(self):
        return [*self.entity.names(), *self.row.titles]

    def value(self, column):
        row = self.row
        if column == 0:
            return self.name_text()
        if column == 1:
            return row.folder.rpartition("/")[2] or row.folder \
                if self.by_folder else row.artist or ""
        return str(row.year or "") if column == 2 else len(row.files)

    def tooltip(self, column):
        if column == 0:
            return self.name_tooltip()
        return self.row.folder if column == 1 and self.by_folder else ""

    def foreground(self, column):
        return alias_brush() if column == 1 and self.by_folder else None

    def _make_children(self):
        entity = self.entity
        rows = [_NameRow(entity.id, alias, "alias", 3)
                for alias in entity.aliases]
        rows += [_NameRow(entity.id, title, "title", 3, count)
                 for title, count in sorted(self.row.titles.items(),
                                            key=lambda item: -item[1])
                 if title != entity.name]
        return rows


class _UnlinkedTagRow(_Row):
    """A person tag linked to nobody."""

    def __init__(self, tag_row, context):
        super().__init__()
        self.tag_row = tag_row
        self.context = context
        self._found = None

    @property
    def key(self):
        """Return what identifies the row (see sections.Selected.key)."""
        return ("tag", self.tag_row.tag)

    def suggestions(self):
        """Return the rows of the entities with the name of the tag."""
        if self._found is None:
            self._found = self.context.catalog.find_persons(self.tag_row.name)
        return self._found

    def sort_key(self, column):
        return self.tag_row.tag.casefold() if column == 0 \
            else self.value(column)

    def value(self, column):
        if column == 0:
            tag = self.tag_row.tag
            return f"{tag} {SUGGESTION_MARK}" if self.suggestions() else tag
        # In the last columns: the tagged files and the total.
        return self.tag_row.count \
            if column >= len(self.context.columns) - 2 else 0

    def tooltip(self, column):
        if column:
            return ""
        tips = [self.tag_row.tag,
                i18nc("@info:tooltip", "Tag linked to nobody"),
                i18nc("@info:tooltip", "Name of its person: %1",
                      self.tag_row.name)]
        if self.suggestions():
            tips.append(_same_as(self.suggestions()))
        return "\n".join(tips)

    def filter_text(self):
        """Return the comparison forms of the names, joined."""
        return " ".join(map(name_key, (self.tag_row.name,
                                       *self.tag_row.tag.split("/"))))

    def role(self, role):
        if role == TAG_ROLE:
            return self.tag_row.tag
        if role == KIND_ROLE:
            return UNLINKED_TAG_KIND
        if role == FILTER_ROLE:
            return self.filter_text()
        if role == SUGGESTION_ROLE:
            return bool(self.suggestions()) or None
        return None


@dataclass
class _Context:
    """What the rows of a section share.

    Attributes:
        catalog (Catalog): The names harvest joined with the entities.
        section (Section): The section.
        columns (list[tuple]): Its columns (see _person_columns).
        kind_counts (dict | None): The files of each kind of each entity.
    """

    catalog: object
    section: Section
    columns: list
    kind_counts: dict | None = None


class EntityModel(QAbstractItemModel):
    """The tree of a section: a row per entity, with its names below.

    The internal id of an index is 0 for the entities, and the id of the
    entity for its names. The view sorts through SectionFilterProxy, which
    asks this model: sorting here reads each key once.
    """

    def __init__(self, titles, rows, count_columns, parent=None):
        """Create the model.

        Args:
            titles (list[str]): The titles of the columns.
            rows (list[_Row]): The rows of the entities.
            count_columns (Iterable[int]): The columns of numbers of files.
            parent (QObject | None): The parent object.
        """
        super().__init__(parent)
        self._titles = list(titles)
        self._count_columns = frozenset(count_columns)
        self._all = rows  # In the original order: the row of id n is n - 1.
        self._rows = list(rows)
        self._sorting = None  # (column, order)
        self._sorted_children = {}  # Row id to its names, as they are shown.
        self._by_key = None
        for position, row in enumerate(rows):
            row.id = position + 1
            row.position = position

    def row_at(self, position):
        """Return the row of an entity."""
        return self._rows[position]

    def indexes_of(self, keys):
        """Return the index of each key (see sections.Selected.key) found."""
        rows = {key: self.row_of_key(key) for key in keys}
        return {key: self.index(row.position, 0)
                for key, row in rows.items() if row is not None}

    def row_of_key(self, key):
        """Return the row with a key (see sections.Selected.key), or None."""
        if self._by_key is None:
            self._by_key = {row.key: row for row in self._all}
        return self._by_key.get(key)

    def row_of(self, index):
        """Return the row of an index, and that of its entity."""
        entity_id = index.internalId()
        if entity_id == 0:
            row = self._rows[index.row()]
            return row, row
        parent = self._all[entity_id - 1]
        return self._children(parent)[index.row()], parent

    def _children(self, row):
        children = self._sorted_children.get(row.id)
        if children is None:
            children = self._sorted(row.children())
            for position, child in enumerate(children):
                child.position = position
            self._sorted_children[row.id] = children
        return children

    def _sorted(self, rows):
        """Return some rows in order; the equal ones keep the original."""
        if self._sorting is None:
            return list(rows)
        column, order = self._sorting
        # The names without files have no number in the column of files.
        return sorted(rows, key=lambda row: row.sort_key(column),
                      reverse=order == Qt.DescendingOrder)

    def _row_of(self, index):
        return self.row_of(index)[0]

    # --- Model ---

    def index(self, row, column, parent=QModelIndex()):
        """Return the index of a cell."""
        if not self.hasIndex(row, column, parent):
            return QModelIndex()
        return self.createIndex(
            row, column, self._rows[parent.row()].id if parent.isValid() else 0)

    def parent(self, index):
        """Return the index of the entity of a name."""
        if not index.isValid() or index.internalId() == 0:
            return QModelIndex()
        return self.createIndex(
            self._all[index.internalId() - 1].position, 0, 0)

    def rowCount(self, parent=QModelIndex()):
        """Return the number of entities, or of names of an entity."""
        if not parent.isValid():
            return len(self._rows)
        if parent.column() or parent.internalId():
            return 0
        return len(self._rows[parent.row()].children())

    def columnCount(self, _parent=QModelIndex()):
        """Return the number of columns."""
        return len(self._titles)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        """Return the titles; the files are sorted from the most first."""
        if orientation != Qt.Horizontal or \
                not 0 <= section < len(self._titles):
            return None
        if role == Qt.DisplayRole:
            return self._titles[section]
        if role == Qt.InitialSortOrderRole and section in self._count_columns:
            return Qt.DescendingOrder
        return None

    def data(self, index, role=Qt.DisplayRole):
        """Return the data of a cell."""
        if not index.isValid():
            return None
        row, column = self._row_of(index), index.column()
        if role == Qt.DisplayRole:
            return row.text(column)
        if role == Qt.ToolTipRole:
            return row.tooltip(column) or None
        if role == Qt.FontRole:
            return row.font(column)
        if role == Qt.ForegroundRole:
            return row.foreground(column)
        if role == Qt.TextAlignmentRole:
            return _COUNT_ALIGNMENT if column in self._count_columns else None
        if role == SORT_ROLE:
            return row.sort_key(column)
        return row.role(role) if column == 0 and role > Qt.UserRole else None

    def sort(self, column, order=Qt.AscendingOrder):
        """Sort the entities, and the names of each one."""
        if not 0 <= column < len(self._titles):
            return
        self.layoutAboutToBeChanged.emit()
        old = self.persistentIndexList()
        kept = [(index.column(), index.internalId(), self._row_of(index))
                for index in old]
        self._sorting = (column, order)
        self._rows = self._sorted(self._all)
        for position, row in enumerate(self._rows):
            row.position = position
        self._sorted_children.clear()
        for _column, entity_id, _row in kept:
            if entity_id:
                self._children(self._all[entity_id - 1])
        self.changePersistentIndexList(old, [
            self.createIndex(row.position, index_column, entity_id)
            for index_column, entity_id, row in kept])
        self.layoutChanged.emit()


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


def _role_tooltip(row, roles):
    """Return the files of each property, for a column of several."""
    if len(roles) < 2:
        return ""
    parts = [f"{role_title(role)}: {len(row.role_files[role])}"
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
        EntityModel: One row per entity, with its name rows.
    """
    if section.is_albums:
        titles = [i18nc("@title:column", "Album"),
                  i18nc("@title:column", "Album artist"),
                  i18nc("@title:column", "Year"),
                  i18nc("@title:column", "Tracks")]
        rows = [_AlbumRow(row) for row in catalog.albums.values()
                if row.files or row.entity.stored]
        return EntityModel(titles, rows, (3,), parent)
    persons = section_rows(catalog, section)
    kind_counts = ({row.entity.id: catalog.kind_counts(row.files(section.roles))
                    for row in persons} if section.by_kind else None)
    columns = _person_columns(section, persons, kind_counts)
    context = _Context(catalog, section, columns, kind_counts)
    rows = [_PersonRow(row, context) for row in persons]
    if section.key == "persons":
        rows += [_UnlinkedTagRow(tag_row, context) for tag_row in tag_rows]
    return EntityModel([title for title, _roles in columns], rows,
                       range(1, len(columns)), parent)


class SectionFilterProxy(QSortFilterProxyModel):
    """Filter of a section: by name, by kind and by suggestions.

    Only the entity rows are filtered; their name rows follow them. The
    names are compared by name_key, so case, accents and letters like "ł"
    are ignored.

    The rows are shown in the order of the model, which sorts them.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._needle = ""
        self._kinds = None
        self._suggestions_only = False

    def sort(self, column, order=Qt.AscendingOrder):
        """Sort the model instead of the rows shown."""
        model = self.sourceModel()
        if isinstance(model, EntityModel):  # Not before the first one.
            model.sort(column, order)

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
        needle = name_key(text or "")
        if needle == self._needle:
            return

        def apply():
            self._needle = needle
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
        row = self.sourceModel().row_at(source_row)
        kind = row.role(KIND_ROLE)
        if self._kinds is None:
            if kind == UNLINKED_TAG_KIND:
                return False
        elif kind not in self._kinds:
            return False
        if self._suggestions_only and not row.suggestions():
            return False
        return not self._needle or self._needle in row.filter_text()
