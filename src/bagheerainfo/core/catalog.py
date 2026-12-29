"""
The names found in the files, grouped by entity.

The *harvest* is what a reading of the metadata index found: the values of
the person properties with the files where each one appears, the albums,
the files of each tag and which of the files are videos, audios
or documents. Reading the Baloo index takes seconds,
so the harvest is kept in a cache (see paths.harvest_path) and read again
only when the index changes (see bagheerasearch.tools.harvest_tools).

The *catalog* joins the harvest with the stored entities (see
entities.EntityIndex): one row per entity, with the files it appears in for
each property, the spellings found and the tags linked to it. Bagheera
Manager shows those rows, and Bagheera Search builds its name expansions
from them.

Classes:
    Harvest: What a reading of the index found.
    PersonRow, AlbumRow: An entity with its files.
    PersonLookups: The lookups by name of a catalog.
    Catalog: The rows of every entity.
"""
import json
import os
import time
from collections import defaultdict

from .files import replace_file
from .log import LazyLogger
from .names import MUSIC_ROLES, PERSON_ROLES, name_key, variant_keys
from .record import Record

logger = LazyLogger(__name__)

HARVEST_VERSION = 3

#: Kinds of file told apart, in order: a file of several kinds (an audio
#: and video file) is counted as the first one.
FILE_KINDS = ("video", "audio", "document")


class AlbumOccurrence(Record):
    """An album as found in the files.

    Attributes:
        title (str): The album title.
        artist (str | None): Its album artist, or the artist of all its files.
        artist_role (str | None): The property the artist comes from
            (AlbumArtist or Artist).
        folder (str | None): The folder of its files, when there is no
            artist.
        year (str | None): The release year.
        files (list[int]): Identifiers of its files.
    """

    def __init__(self, title, artist=None, artist_role=None, folder=None,
                 year=None, files=None):
        self.title = title
        self.artist = artist
        self.artist_role = artist_role
        self.folder = folder
        self.year = year
        self.files = [] if files is None else files


class Harvest(Record):
    """What a reading of the metadata index found.

    Attributes:
        values (dict[str, dict[str, list[int]]]): Property to each value and
            the identifiers of the files having it.
        albums (list[AlbumOccurrence]): The albums.
        tags (dict[str, list[int]]): Each tag to the identifiers of its
            files.
        kinds (dict[str, list[int]]): Kind of file (see FILE_KINDS) to the
            identifiers of the files of the values of that kind (not those
            that only have tags).
        index_mtime (float): Modification time of the index read.
        created (float): When it was read.
    """

    def __init__(self, values=None, albums=None, tags=None, kinds=None,
                 index_mtime=0.0, created=0.0):
        self.values = {} if values is None else values
        self.albums = [] if albums is None else albums
        self.tags = {} if tags is None else tags
        self.kinds = {} if kinds is None else kinds
        self.index_mtime = index_mtime
        self.created = created

    def to_json(self):
        """Return the harvest as a JSON object."""
        return {
            "version": HARVEST_VERSION,
            "index_mtime": self.index_mtime,
            "created": self.created,
            "values": self.values,
            "albums": [album.__dict__ for album in self.albums],
            "tags": self.tags,
            "kinds": self.kinds,
        }

    @classmethod
    def from_json(cls, data):
        """Return the harvest of a JSON object, or None if it is not one."""
        if not isinstance(data, dict) or data.get("version") != HARVEST_VERSION:
            return None
        try:
            return cls(
                values={str(role): {str(value): [int(item) for item in files]
                                    for value, files in values.items()}
                        for role, values in data.get("values", {}).items()},
                albums=[AlbumOccurrence(**album)
                        for album in data.get("albums", [])],
                tags={str(tag): [int(item) for item in files]
                      for tag, files in data.get("tags", {}).items()},
                kinds={str(kind): [int(item) for item in files]
                       for kind, files in data.get("kinds", {}).items()},
                index_mtime=float(data.get("index_mtime", 0.0)),
                created=float(data.get("created", 0.0)),
            )
        except (TypeError, ValueError, AttributeError):
            logger.warning("Ignoring an unreadable names harvest")
            return None

    @classmethod
    def load(cls, path):
        """Read a harvest from a file; None when missing or unreadable."""
        try:
            with open(path, encoding="utf-8") as file:
                return cls.from_json(json.load(file))
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            logger.warning("Could not read the names harvest %s", path,
                           exc_info=True)
            return None

    def rename_tag(self, old, new):
        """Rename a tag and those below it, as was done in the files.

        Args:
            old (str): The full tag.
            new (str): Its new name; when the tag exists, both are joined.
        """
        tags = {}
        for tag, files in self.tags.items():
            if tag == old or tag.startswith(old + "/"):
                tag = new + tag[len(old):]
            known = tags.get(tag)
            tags[tag] = files if known is None else sorted({*known, *files})
        self.tags = tags

    def save(self, path):
        """Write the harvest to a file, replacing it atomically."""
        folder = os.path.dirname(path) or "."
        os.makedirs(folder, exist_ok=True)
        if not self.created:
            self.created = time.time()
        # At once: json.dump writes it in pieces, three times slower.
        text = json.dumps(self.to_json(), ensure_ascii=False)
        with replace_file(path) as file:
            file.write(text)


class PersonRow(Record):
    """An entity of the person properties with its files.

    Attributes:
        entity (Entity): The entity.
        role_files (dict[str, set[int]]): Property to the files crediting the
            entity in it.
        spellings (dict[str, set[int]]): Each credited name found for the
            entity to its files.
        values (dict[str, set[str]]): Property to the values crediting the
            entity (as found in the files).
        tag_files (dict[str, set[int]]): Each linked tag to its files.
    """

    def __init__(self, entity, role_files=None, spellings=None, values=None,
                 tag_files=None):
        self.entity = entity
        self.role_files = defaultdict(set) if role_files is None else role_files
        self.spellings = defaultdict(set) if spellings is None else spellings
        self.values = defaultdict(set) if values is None else values
        self.tag_files = {} if tag_files is None else tag_files

    def files(self, roles=None):
        """Return the files crediting the entity in some properties."""
        result = set()
        for role, files in self.role_files.items():
            if roles is None or role in roles:
                result |= files
        return result

    def count(self, roles=None):
        """Return how many files credit the entity in some properties."""
        if roles is not None and len(roles) == 1:
            return len(self.role_files.get(roles[0], ()))
        return len(self.files(roles))

    def roles(self):
        """Return the properties with files, in PERSON_ROLES order."""
        return [role for role in PERSON_ROLES if self.role_files.get(role)]

    def spelling_counts(self):
        """Return each spelling with its number of files, most used first."""
        return sorted(((name, len(files))
                       for name, files in self.spellings.items()),
                      key=lambda item: (-item[1], item[0].casefold()))

    def tag_count(self):
        """Return how many files have some of the linked tags."""
        return len(set().union(*self.tag_files.values()))

    def total_count(self):
        """Return how many files credit the entity or have its tags.

        A file that does both, or has several of the tags, is counted once.
        """
        return len(self.files().union(*self.tag_files.values()))


class AlbumRow(Record):
    """An album with its files.

    Attributes:
        entity (Entity): The album entity.
        artist (str | None): Album artist (or artist of all its files).
        artist_role (str | None): Property the artist comes from.
        folder (str | None): Folder of the files, without artist.
        year (str | None): Release year.
        files (set[int]): Its files.
        titles (dict[str, int]): Titles found, with their number of files.
    """

    def __init__(self, entity, artist=None, artist_role=None, folder=None,
                 year=None, files=None, titles=None):
        self.entity = entity
        self.artist = artist
        self.artist_role = artist_role
        self.folder = folder
        self.year = year
        self.files = set() if files is None else files
        self.titles = defaultdict(int) if titles is None else titles


class PersonLookups:
    """The rows of the names, whatever keeps them: this process (see Catalog)
    or a file (see names_table).

    Attributes:
        persons: Rows of the person entities by entity identifier.
        _by_spelling: name_key of a name to the identifiers of its entities.
        _by_variant: Loose form of a name to the identifiers.
    """

    def person(self, entity_id):
        """Return the row of a person entity, or None."""
        return self.persons.get(entity_id)

    def _rows(self, ids, role):
        rows = (self.persons[entity_id] for entity_id in ids
                if entity_id in self.persons)
        return sorted((row for row in rows if role is None
                       or row.role_files.get(role)
                       or (row.entity.stored and row.entity.matches_role(role)
                           and not row.role_files)),
                      key=lambda row: row.entity.name.casefold())

    def find_persons(self, name, role=None):
        """Return the rows with a name (stored names, tags or spellings).

        Args:
            name (str): The name.
            role (str | None): Only rows with files in that property (or
                stored rows without files that can be credited in it).

        Returns:
            list[PersonRow]: The rows, sorted by name.
        """
        return self._rows(self._by_spelling.get(name_key(name), ()), role)

    def variant_matches(self, name, role=None):
        """Return the rows sharing a loose form with a name."""
        ids = set()
        for key in variant_keys(name):
            ids |= self._by_variant.get(key, set())
        return self._rows(ids, role)


class Catalog(PersonLookups):
    """The rows of every entity: the harvest joined with the entities.

    Attributes:
        index (EntityIndex): The stored entities and credits.
        harvest (Harvest | None): What the index reading found.
        persons (dict[str, PersonRow]): Rows of the person entities by
            entity identifier.
        albums (dict[str, AlbumRow]): Rows of the albums by identifier.
        ignored (dict[str, dict[str, int]]): Values crediting nobody, with
            their number of files by property.
    """

    def __init__(self, harvest, index):
        self.index = index
        self.harvest = harvest
        self._kind_files = {kind: frozenset(files) for kind, files in
                            (harvest.kinds if harvest is not None else {}).items()}
        self.persons = {}
        self.albums = {}
        self.ignored = defaultdict(dict)
        self._by_spelling = defaultdict(set)
        self._by_variant = defaultdict(set)
        for entity in index.entities():
            if entity.is_album:
                self.albums[entity.id] = AlbumRow(
                    entity, artist=entity.artist, folder=entity.folder)
            else:
                self.persons[entity.id] = PersonRow(entity)
        if harvest is not None:
            self._add_values(harvest)
            self._add_albums(harvest)
        for row in self.persons.values():
            entity = row.entity
            if not entity.stored and row.spellings:
                entity.name = row.spelling_counts()[0][0]
            tags = harvest.tags if harvest is not None else {}
            row.tag_files = {tag: set(tags.get(tag, ())) for tag in entity.tags}
            for name in (*index.person_names(entity), *row.spellings):
                self._by_spelling[name_key(name)].add(entity.id)
                for key in variant_keys(name):
                    self._by_variant[key].add(entity.id)

    def _add_values(self, harvest):
        for role in PERSON_ROLES:
            for value, files in harvest.values.get(role, {}).items():
                names = self.index.credited_names(value, role)
                if not names:
                    counts = self.ignored[value]
                    counts[role] = counts.get(role, 0) + len(files)
                    continue
                for name in names:
                    for entity in self.index.resolve_name(name, role):
                        row = self.persons.get(entity.id)
                        if row is None:
                            row = self.persons[entity.id] = PersonRow(entity)
                        row.role_files[role].update(files)
                        row.spellings[name].update(files)
                        row.values[role].add(value)

    def _add_albums(self, harvest):
        for album in harvest.albums:
            entity = self.index.resolve_album(album.title, album.artist,
                                              album.folder)
            row = self.albums.get(entity.id)
            if row is None:
                row = self.albums[entity.id] = AlbumRow(entity)
            row.artist = row.artist or album.artist
            row.artist_role = row.artist_role or album.artist_role
            row.folder = row.folder or album.folder
            row.year = row.year or album.year
            row.files.update(album.files)
            row.titles[album.title] += len(album.files)
        for row in self.albums.values():
            if not row.entity.stored and row.titles:
                row.entity.name = max(row.titles.items(),
                                      key=lambda item: item[1])[0]

    def kind_counts(self, files):
        """Return how many of some files are of each kind.

        Args:
            files (Iterable[int]): Identifiers of files of the harvest.

        Returns:
            dict[str, int]: The number of files of each kind of FILE_KINDS,
            and of "other" for the rest (images, for example).
        """
        counts = {}
        left = set(files)
        for kind in FILE_KINDS:
            found = left & self._kind_files.get(kind, frozenset())
            counts[kind] = len(found)
            left -= found
        counts["other"] = len(left)
        return counts

    def album(self, entity_id):
        """Return the row of an album, or None."""
        return self.albums.get(entity_id)

    def suggestions(self, row):
        """Return the other rows that may be the same entity as a row."""
        ids = set()
        names = (*row.entity.names(), *row.spellings)
        for name in names:
            for key in variant_keys(name):
                ids |= self._by_variant.get(key, set())
        ids.discard(row.entity.id)
        return [self.persons[entity_id] for entity_id in sorted(ids)
                if entity_id in self.persons]

    def music_rows(self):
        """Return the rows with files in a music property."""
        return [row for row in self.persons.values()
                if any(row.role_files.get(role) for role in MUSIC_ROLES)]
