"""
Integrity of the names: contradictions between aliases, splits and Wikidata.

The names of an entity come from several places: the user's aliases, the
names imported from Wikidata, the aliases of its linked tags and the splits
of the values of the files. Each one is correct when it is saved, but two of
them may contradict each other: an imported name that another person already
has, an alias equal to a value that is split now, a split that gives a name
which is split itself... Nothing fails then; the files are credited to the
wrong entity, or to two.

find_problems looks for those contradictions and for damaged records. It
only reads: every Problem says which Fix could solve it, and the application
does it when the user chooses it. The texts are the application's too (see
bagheeramanager.gui.integrity_dialog).

Classes:
    Fix: A change that solves a problem.
    Problem: A problem found.

Functions:
    find_problems: The problems of the names.
"""
from collections import defaultdict
from dataclasses import dataclass

from .aliases import tag_name
from .names import PERSON_ROLES, name_key, name_words

#: Severities, from the most to the least serious. An error credits files to
#: a wrong entity or loses data; a warning probably does; a note is harmless.
ERROR = "error"
WARNING = "warning"
NOTE = "note"
SEVERITIES = (ERROR, WARNING, NOTE)

#: Codes of the problems, in the order they are listed, with their severity.
PROBLEM_SEVERITIES = {
    "unreadable_record": ERROR,
    "same_wikidata": ERROR,
    "shared_tag": ERROR,
    "shared_name": ERROR,
    "shared_album": ERROR,
    "lost_album": ERROR,
    "split_key": ERROR,
    "split_name": WARNING,
    "split_chain": WARNING,
    "split_unrelated": WARNING,
    "similar_name": WARNING,
    "short_imported_name": WARNING,
    "different_cards": WARNING,
    "missing_card": WARNING,
    "missing_tag": WARNING,
    "split_same_entity": NOTE,
    "alias_without_tag": NOTE,
    "unused_card": NOTE,
    "unused_split": NOTE,
}

# Shortest name compared letter by letter: in shorter ones a different
# letter usually is a different name ("Ana", "Ava").
_MIN_SIMILAR_LENGTH = 8


@dataclass(frozen=True)
class Fix:
    """A change that solves a problem.

    Attributes:
        action (str): ``"join"`` (the entities of the problem),
            ``"remove_name"``, ``"unlink_tag"``, ``"share_card"``,
            ``"forget_card"``, ``"clear_kind"``, ``"delete_entity"``,
            ``"set_credit"``, ``"move_credit"`` or ``"delete_credit"``.
        entity_id (str | None): The entity changed.
        text (str): The name, the tag or the value changed.
        names (tuple[str, ...]): The names of the split (set_credit); the
            wrong key and the names (move_credit).
    """

    action: str
    entity_id: str | None = None
    text: str = ""
    names: tuple = ()


@dataclass(frozen=True)
class Problem:
    """A problem found in the names.

    Attributes:
        code (str): What it is (see PROBLEM_SEVERITIES).
        entity_ids (tuple[str, ...]): The entities it is about.
        subject (str): The tag, the value or the record it is about, when it
            is not an entity.
        names (tuple[str, ...]): The names, tags or other details of it.
        fixes (tuple[Fix, ...]): The changes that could solve it.
    """

    code: str
    entity_ids: tuple = ()
    subject: str = ""
    names: tuple = ()
    fixes: tuple = ()

    @property
    def severity(self):
        """One of SEVERITIES."""
        return PROBLEM_SEVERITIES[self.code]

    @property
    def key(self):
        """Identity of the problem, the same each time it is found.

        It changes when something else becomes part of the problem, so a
        dismissed one is shown again then.
        """
        return "\x1f".join((self.code, self.subject, *self.entity_ids, "",
                            *sorted(self.names)))


def find_problems(catalog, alias_index=None, records=None, known_tags=None):
    """Return the problems of the names, the most serious first.

    Args:
        catalog (Catalog): The stored entities joined with the names of the
            files. Without a harvest, what depends on the files is not
            checked.
        alias_index (AliasIndex | None): The aliases of the tags.
        records (dict | None): State of the stored records (see
            store.check_records); None does not check it.
        known_tags (Collection[str] | None): Every existing tag; None does
            not look for missing tags.

    Returns:
        list[Problem]: The problems, sorted by PROBLEM_SEVERITIES.
    """
    problems = []
    if records is not None:
        problems += _record_problems(catalog, records)
    problems += _shared_problems(catalog)
    problems += _entity_problems(catalog)
    problems += _split_problems(catalog)
    if known_tags:
        problems += _tag_problems(catalog, alias_index, known_tags)
    order = {code: position
             for position, code in enumerate(PROBLEM_SEVERITIES)}
    problems.sort(key=lambda problem: order[problem.code])
    return problems


def _record_problems(catalog, records):
    """Yield the damaged records and the cards that do not match."""
    for database, key in records["unreadable"]:
        yield Problem("unreadable_record", subject=key, names=(database,))
    index = catalog.index
    cards = records["cards"]
    tag_cards = records["tag_cards"]
    used = set(tag_cards.values())
    for entity in index.entities():
        if entity.info:
            used.add(entity.info)
            if entity.info not in cards:
                yield Problem("missing_card", (entity.id,),
                              fixes=(Fix("forget_card", entity.id),))
                continue
        for tag in entity.tags:
            card = tag_cards.get(tag)
            if card != entity.info and (card is None or card in cards):
                yield Problem("different_cards", (entity.id,), tag,
                              fixes=(Fix("share_card", entity.id, tag),))
    for tag, card in tag_cards.items():
        if card not in cards:
            yield Problem("missing_card", subject=tag)
    for card in sorted(cards.keys() - used):
        yield Problem("unused_card", subject=card, names=(cards[card],))


def _removable(entity, key):
    """Return whether a name of an entity can be taken from it."""
    return key != name_key(entity.name) and any(
        name_key(name) == key
        for name in (*entity.aliases, *entity.imported_names()))


def _roles_overlap(entities):
    """Return whether two of some entities answer for the same property."""
    seen = set()
    for entity in entities:
        roles = set(entity.roles or PERSON_ROLES)
        if seen & roles:
            return True
        seen |= roles
    return False


def _shared_problems(catalog):
    """Yield the names, tags and Wikidata items that several entities have.

    The entities are told once, with everything they share.
    """
    index = catalog.index
    shared = defaultdict(dict)  # Entities -> key and spelling of each name.
    for key, ids in index.shared_names().items():
        ids = tuple(sorted(ids))
        entities = [index.get(entity_id) for entity_id in ids]
        if _roles_overlap(entities):
            shared[ids][key] = next(
                name for name in index.person_names(entities[0])
                if name_key(name) == key)
    tags = defaultdict(list)
    for tag, ids in index.linked_tags().items():
        if len(ids) > 1:
            tags[tuple(sorted(ids))].append(tag)
    items = defaultdict(list)
    for entity in index.entities():
        if entity.ids.get("wikidata"):
            items[entity.ids["wikidata"]].append(entity.id)
    items = {tuple(sorted(ids)): item for item, ids in items.items()
             if len(ids) > 1}

    for ids, item in items.items():
        albums = any(index.get(entity_id).is_album for entity_id in ids)
        yield Problem("same_wikidata", ids, item,
                      fixes=() if albums else (Fix("join"),))
    for ids, linked in tags.items():
        if ids not in items:
            yield Problem(
                "shared_tag", ids, names=tuple(sorted(linked)),
                fixes=(Fix("join"), *(Fix("unlink_tag", entity_id, tag)
                                      for tag in sorted(linked)
                                      for entity_id in ids)))
    for ids, names in shared.items():
        if ids in items or ids in tags:
            continue
        removals = [Fix("remove_name", entity_id, name)
                    for key, name in names.items() for entity_id in ids
                    if _removable(index.get(entity_id), key)]
        yield Problem("shared_name", ids, names=tuple(names.values()),
                      fixes=(Fix("join"), *removals))
    albums = defaultdict(list)
    for key, ids in index.shared_albums().items():
        albums[tuple(sorted(ids))].append(key)
    for ids in albums:
        if ids not in items:
            yield Problem("shared_album", ids)


def _entity_problems(catalog):
    """Yield the entities with a wrong kind or a doubtful imported name."""
    for row in catalog.albums.values():
        entity = row.entity
        if entity.stored and not (entity.artist or entity.folder or row.files):
            # An album has an artist or a folder: this was a person.
            yield Problem("lost_album", (entity.id,),
                          fixes=(Fix("clear_kind", entity.id),))
    for row in catalog.persons.values():
        entity = row.entity
        if not entity.imported:
            continue
        own = {name_key(name) for name in entity.names(imported=False)}
        found = {name_key(name): name for name in row.spellings}
        for name in entity.imported_names():
            key = name_key(name)
            # One word ("Asimov") may be somebody else's, and files have it.
            if key in found and key not in own and len(name_words(key)) < 2:
                yield Problem("short_imported_name", (entity.id,),
                              names=(found[key],),
                              fixes=(Fix("remove_name", entity.id, name),))


def _split_problems(catalog):
    """Yield the contradictions between the splits and the other names."""
    index = catalog.index
    values = defaultdict(dict)  # name_key of each value -> its properties.
    if catalog.harvest is not None:
        for role in PERSON_ROLES:
            for value in catalog.harvest.values.get(role, {}):
                values[name_key(value)].setdefault(role, value)

    # Names that their own value does not credit: no file has them.
    credits = index.credits()
    for entity in index.entities():
        if entity.is_album:
            continue
        for name in entity.names():
            key = name_key(name)
            if key in credits:
                split = credits[key][1]
            elif key in values:
                roles = [role for role in values[key]
                         if entity.matches_role(role)]
                splits = [index.credited_names(values[key][role], role)
                          for role in roles]
                if not splits or any(
                        key == name_key(credited)
                        for names in splits for credited in names):
                    continue
                split = splits[0]
            else:
                continue
            if any(name_key(credited) == key for credited in split):
                continue
            fixes = ()
            if _removable(entity, key):
                fixes = (Fix("remove_name", entity.id, name),)
            elif entity.only_kind():
                row = catalog.person(entity.id)
                if row is not None and not row.role_files:
                    fixes = (Fix("delete_entity", entity.id),)
            yield Problem("split_name", (entity.id,), name, tuple(split),
                          fixes)

    for key, (value, names) in credits.items():
        restore = Fix("delete_credit", text=value)
        if key != name_key(value):
            yield Problem("split_key", subject=value, names=tuple(names),
                          fixes=(Fix("move_credit", None, value, (key, *names)),))
            continue
        if catalog.harvest is not None and key not in values:
            yield Problem("unused_split", subject=value, names=tuple(names),
                          fixes=(restore,))
        yield from _credited_problems(catalog, value, names, restore)
    if catalog.harvest is not None:
        yield from _similar_problems(catalog)


def _credited_problems(catalog, value, names, restore):
    """Yield the problems of the names given to a value by the user."""
    index = catalog.index
    final = []
    for name in names:
        record = index.credit_record(name)
        own = name_key(name) == name_key(value)
        final += [name] if own or record is None else record
    if [name_key(name) for name in final] != [name_key(name)
                                              for name in names]:
        yield Problem("split_chain", subject=value, names=tuple(names),
                      fixes=(Fix("set_credit", None, value, tuple(final)),
                             restore))
        return
    credited = defaultdict(list)
    for name in names:
        for entity in index.resolve_name(name):
            credited[entity.id].append(name)
    for entity_id, found in credited.items():
        if len(found) > 1:
            yield Problem("split_same_entity", (entity_id,), value,
                          tuple(found), (restore,))
    words = set(name_words(value))
    for name in names:
        known = set(name_words(name))
        for entity in index.stored_for_name(name):
            for other in index.person_names(entity):
                known.update(name_words(other))
        if not any(_similar_words(one, other)
                   for one in known for other in words):
            yield Problem("split_unrelated", subject=value, names=(name,),
                          fixes=(restore,))


def _similar_words(one, other):
    """Return whether two words are equal or differ in one letter."""
    return one == other or (min(len(one), len(other)) > 3
                            and _one_letter_apart(one, other))


def _one_letter_apart(one, other):
    """Return whether one letter added, removed or changed joins two texts."""
    if len(one) > len(other):
        one, other = other, one
    if len(other) - len(one) > 1 or one == other:
        return False
    start = 0
    while start < len(one) and one[start] == other[start]:
        start += 1
    rest = start + 1 if len(one) == len(other) else start
    return one[rest:] == other[start + 1:]


def _similar_problems(catalog):
    """Yield the names typed in a split that are almost another name.

    Only the names written by the user are compared, with every name: a
    letter wrong there makes a new person.
    """
    index = catalog.index
    typed = {name_key(name): name
             for _value, names in index.credits().values() for name in names}
    words = {word for key in typed for word in key.split()}
    by_word = defaultdict(set)
    for entity_id, row in catalog.persons.items():
        # Usually the name of an entity is also its only spelling.
        for name in {*row.entity.names(), *row.spellings}:
            key = name_key(name)
            for word in words.intersection(key.split()):
                by_word[word].add((key, name, entity_id))
    told = set()
    for key, name in typed.items():
        words = key.split()
        if len(key) < _MIN_SIMILAR_LENGTH or len(words) < 2:
            continue
        ids = {entity.id for entity in index.resolve_name(name)}
        candidates = set().union(*(by_word.get(word, ()) for word in words))
        for other_key, other, entity_id in sorted(candidates):
            if entity_id in ids or not _one_letter_apart(key, other_key) or \
                    any(len(one) < 4 for one in set(words).symmetric_difference(
                        other_key.split())):
                continue
            for own_id in ids:
                pair = tuple(sorted((own_id, entity_id)))
                if pair not in told and own_id in catalog.persons:
                    told.add(pair)
                    yield Problem("similar_name", pair, names=(name, other),
                                  fixes=(Fix("join"),))


def _tag_problems(catalog, alias_index, known_tags):
    """Yield the links and aliases of tags that do not exist."""
    known = set()
    for tag in known_tags:
        while tag not in known:
            known.add(tag)
            parent = tag.rpartition("/")[0]
            if not parent:
                break
            tag = parent
    for tag, ids in catalog.index.linked_tags().items():
        if tag not in known:
            for entity_id in sorted(ids):
                yield Problem("missing_tag", (entity_id,), tag,
                              fixes=(Fix("unlink_tag", entity_id, tag),))
    for tag in alias_index.tags() if alias_index is not None else ():
        aliases = alias_index.aliases(tag)
        if tag not in known and not _has_every_name(catalog.index, aliases):
            yield Problem("alias_without_tag", subject=tag,
                          names=tuple(aliases) or (tag_name(tag),))


def _has_every_name(index, names):
    """Return whether one entity has all of some names.

    The aliases of a tag that is or was linked to a person are also theirs:
    nothing is lost with the tag.
    """
    owners = [{entity.id for entity in index.stored_for_name(name)}
              for name in names]
    return bool(owners) and bool(set.intersection(*owners))
