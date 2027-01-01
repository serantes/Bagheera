"""
The names that a person and the tags linked to them share.

A tag keeps its own aliases (see aliases), and so does an entity (see
entities). While they are linked they stand for the same person, so they
have the same aliases and the same real name: what is added to one, or
removed from it, changes in the other. Both keep a copy, so the searches read
only the one they need, and each goes on with its own after unlinking them.

These are the rules, without a database; store.TagInformationStore applies
them in the transaction that writes one of the two.

* Linking joins the aliases. The real name of the person wins, if they have
  one.
* The name of the person becomes an alias of the tag when they are linked and
  when the name changes, but it can be removed from the tag: it is not an
  alias of the person.
* The last level of the tag is not made an alias of the person, unless it is
  the real name: the index already takes it as one of their names (see
  entities.EntityIndex.person_names).
* The imported names of the person (Wikidata) are aliases of the tag like the
  others, but the person keeps them apart: another import replaces them in
  both, and the tag loses them when it is no longer linked. Removing one from
  the tag removes it from the person.
* A name with one of the separators of the tags ("García, Ana") cannot be an
  alias of a tag, so only the person has it.

Functions:
    share_names: Share the names of an entity with its tags.
    with_tag_names: An entity with what has changed in the names of its tag.
    without_imported: The names of a tag without those the entity imported.
"""
from .aliases import (
    FORBIDDEN_ALIAS_CHARACTERS, clean_aliases, normalize_name,
    resolve_real_name, tag_name)
from .names import clean_names, name_key


def share_names(entity, old, records):
    """Share the names of an entity with the tags linked to it.

    Args:
        entity (Entity): The entity, as it is going to be stored.
        old (Entity | None): The entity as it is stored: the names it no
            longer has are removed from the tags it was already linked to.
            None when it is not stored, or to share them as if all its tags
            had just been linked.
        records (Mapping[str, tuple[list[str], str | None]]): The aliases and
            the real name of each of its tags.

    Returns:
        tuple[Entity, dict[str, tuple[list[str], str | None]]]: A copy of the
        entity with the names of its tags, and what each tag has now.
    """
    entity = entity.copy()
    linked = () if old is None else old.tags
    gone = () if old is None else (
        set(map(name_key, old.names())) - set(map(name_key, entity.names())))
    imported = entity.imported_names()
    imported_keys = set(map(name_key, imported))
    renamed = old is not None and name_key(old.name) != name_key(entity.name)
    marked = old is not None and name_key(old.real) != name_key(entity.real)

    kept = {}
    for tag, (aliases, real) in records.items():
        if tag in linked:
            aliases = [alias for alias in aliases if name_key(alias) not in gone]
        kept[tag] = aliases
        # A tag just linked only has aliases given by the user.
        entity.aliases.extend(
            alias for alias in aliases
            if tag not in linked or name_key(alias) not in imported_keys)
        # A mark just removed from the entity does not come back.
        if real and not entity.real and not (marked and tag in linked):
            entity.real = real
            entity.aliases.append(real)  # It may be the name of the tag.
    entity.aliases = clean_names(entity.aliases, exclude=[entity.name])

    shared = {}
    for tag, aliases in kept.items():
        names = [*entity.aliases, *imported]
        if renamed or tag not in linked:
            names.insert(0, entity.name)
        aliases = _in_order(clean_aliases(tag, [*aliases, *(
            name for name in names
            if not any(char in name for char in FORBIDDEN_ALIAS_CHARACTERS))]),
            entity.aliases)
        shared[tag] = aliases, resolve_real_name(tag, aliases, entity.real)
    return entity, shared


def _in_order(aliases, names):
    """Return some aliases with those also in names in the order of names.

    The others stay in their place.
    """
    order = {normalize_name(name): position
             for position, name in enumerate(names)}
    common = iter(sorted(
        (alias for alias in aliases if normalize_name(alias) in order),
        key=lambda alias: order[normalize_name(alias)]))
    return [next(common) if normalize_name(alias) in order else alias
            for alias in aliases]


def with_tag_names(entity, tag, before, after):
    """Return an entity with what has changed in the names of its tag.

    Args:
        entity (Entity): The entity the tag is linked to.
        tag (str): The full tag.
        before (tuple[list[str], str | None]): The aliases and the real name
            that the tag had.
        after (tuple[list[str], str | None]): Those it has now.

    Returns:
        Entity: A copy, without the names removed from the tag and with the
        other aliases in the order of the tag.
    """
    (old_aliases, old_real), (aliases, real) = before, after
    # An alias that is now the name of the tag has not been removed.
    gone = set(map(normalize_name, old_aliases)) - set(
        map(normalize_name, (tag_name(tag), *aliases)))
    entity = entity.copy()
    entity.imported = {
        source: [name for name in names if normalize_name(name) not in gone]
        for source, names in entity.imported.items()}
    only_imported = _only_imported(entity)
    entity.aliases = [
        *(alias for alias in aliases if name_key(alias) not in only_imported),
        *(alias for alias in entity.aliases
          if normalize_name(alias) not in gone)]
    if normalize_name(old_real) != normalize_name(real):
        entity.real = real
        if real:
            entity.aliases.append(real)
    return entity


def _only_imported(entity):
    """Return the name_key of the names an entity has only by an import."""
    return set(map(name_key, entity.imported_names())) - set(
        map(name_key, entity.names(imported=False)))


def without_imported(entity, tag, record):
    """Return the names of a tag without those the entity imported.

    Args:
        entity (Entity): The entity the tag has been linked to.
        tag (str): The full tag.
        record (tuple[list[str], str | None]): The aliases and the real name
            of the tag.

    Returns:
        tuple[list[str], str | None]: Those it keeps.
    """
    only_imported = _only_imported(entity)
    aliases = [alias for alias in record[0]
               if name_key(alias) not in only_imported]
    return aliases, resolve_real_name(tag, aliases, record[1])
