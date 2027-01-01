"""Tests for the names shared by a person and the tags linked to them."""
import lmdb
import pytest

from bagheerainfo.core import store as store_module
from bagheerainfo.core.aliases import encode_aliases
from bagheerainfo.core.backup import read_backup, restore_backup, write_backup
from bagheerainfo.core.catalog import Catalog, Harvest
from bagheerainfo.core.entities import Entity, EntityIndex, implicit_person
from bagheerainfo.core.integrity import find_problems
from bagheerainfo.core.store import TagInformationStore, entity_changes
from bagheerasearch.tools.alias_tools import expand_tag_aliases

TAG = "Person/Ana García"
OTHER_TAG = "Travel/Anita"


@pytest.fixture
def store(tmp_path):
    return TagInformationStore(str(tmp_path / "store"))


def _person(store, name="Ana García", aliases=(), real=None, tags=()):
    """Store a person and link some tags to them."""
    person = implicit_person(name)
    person.aliases, person.real = list(aliases), real
    person = store.save_entity(person)
    for tag in tags:
        person = store.link_tag(person, tag)
    return person


def _put_raw(store, entity, tags=None):
    """Write a person and their tags as the versions without sharing did."""
    with store.env.begin(write=True) as txn:
        txn.put(entity.id.encode(), entity.encode(), db=store.entities_db)
        for tag, (aliases, real) in (tags or {}).items():
            txn.put(tag.encode(), encode_aliases(aliases, real),
                    db=store.aliases_db)


# --- Linking ---


def test_a_tag_without_person_keeps_its_aliases_to_itself(store):
    person = _person(store, aliases=["Anita"])
    store.set_aliases(TAG, ["Nita"])
    assert store.get_aliases(TAG) == ["Nita"]
    assert store.get_entity(person.id).aliases == ["Anita"]


def test_linking_joins_the_aliases_of_both(store):
    store.set_aliases(TAG, ["Nita"], real_name="Nita")
    person = _person(store, aliases=["Anita"], tags=[TAG])
    assert person.aliases == ["Anita", "Nita"] and person.real == "Nita"
    assert store.get_entity(person.id) == person
    assert store.get_aliases(TAG) == ["Anita", "Nita"]
    assert store.get_real_name(TAG) == "Nita"


def test_the_real_name_of_the_person_wins(store):
    store.set_aliases(TAG, ["Nita"], real_name="Nita")
    person = _person(store, aliases=["Anita"], real="Anita", tags=[TAG])
    assert person.real == store.get_real_name(TAG) == "Anita"
    assert "Nita" in person.aliases


def test_the_name_of_the_person_finds_a_tag_with_another_name(store):
    person = _person(store, tags=[OTHER_TAG])
    assert store.get_aliases(OTHER_TAG) == ["Ana García"]
    assert person.aliases == []  # The tag itself is told apart.
    assert expand_tag_aliases('tags:"Ana García"', store.alias_index()) == \
        f'(tags:"Ana García" OR tags="{OTHER_TAG}")'


def test_the_name_of_the_tag_marked_as_real_is_an_alias_of_the_person(store):
    store.set_aliases(OTHER_TAG, [], real_name="Anita")
    person = _person(store, tags=[OTHER_TAG])
    assert person.aliases == ["Anita"] and person.real == "Anita"


def test_unlinking_leaves_each_with_its_own_copy(store):
    person = _person(store, aliases=["Anita"], tags=[TAG])
    person = store.unlink_tag(person, TAG)
    assert person.aliases == store.get_aliases(TAG) == ["Anita"]
    store.set_aliases(TAG, ["Nita"])
    assert store.get_entity(person.id).aliases == ["Anita"]
    person.aliases = []
    store.save_entity(person)
    assert store.get_aliases(TAG) == ["Nita"]


def test_forgetting_the_person_leaves_the_aliases_in_the_tag(store):
    person = _person(store, aliases=["Anita"], tags=[TAG])
    store.delete_entity(person.id)
    assert store.get_aliases(TAG) == ["Anita"]
    store.set_aliases(TAG, ["Nita"])
    assert store.get_aliases(TAG) == ["Nita"]


# --- Changes while they are linked ---


def test_changes_in_the_person_reach_all_their_tags(store):
    person = _person(store, aliases=["Anita"], tags=[TAG, OTHER_TAG])
    person.aliases, person.real = ["Nita", "Anita"], "Nita"
    store.save_entity(person)
    assert store.get_aliases(TAG) == ["Nita", "Anita"]
    assert store.get_aliases(OTHER_TAG) == ["Ana García", "Nita"]
    assert store.get_real_name(TAG) == store.get_real_name(OTHER_TAG) == "Nita"
    store.set_entity_aliases(store.get_entity(person.id), ["Anita"], None)
    assert store.all_aliases() == {
        TAG: (["Anita"], None), OTHER_TAG: (["Ana García"], None)}


def test_changes_in_a_tag_reach_the_person_and_the_other_tags(store):
    person = _person(store, aliases=["Anita"], tags=[TAG, "People/Ana García"])
    assert store.set_aliases(TAG, ["Nita", "Anita"], "Nita") == ["Nita", "Anita"]
    stored = store.get_entity(person.id)
    assert stored.aliases == ["Nita", "Anita"] and stored.real == "Nita"
    assert store.get_aliases("People/Ana García") == ["Nita", "Anita"]
    # Removing the alias with the mark takes it from everybody.
    store.set_aliases(TAG, ["Anita"])
    stored = store.get_entity(person.id)
    assert stored.aliases == ["Anita"] and stored.real is None
    assert store.all_aliases() == {
        TAG: (["Anita"], None), "People/Ana García": (["Anita"], None)}
    store.delete_aliases(TAG)
    assert store.get_entity(person.id).aliases == []
    assert store.all_aliases() == {}


def test_changing_something_else_of_the_person_keeps_the_names(store):
    person = _person(store, aliases=["Anita"], tags=[TAG])
    before = store.all_aliases()
    person.kind = "person"
    store.save_entity(person)
    store.save_entity_info(person, "# Ana\n")
    assert store.all_aliases() == before
    assert store.get_entity(person.id).aliases == ["Anita"]


def test_using_an_alias_as_the_name_of_the_person(store):
    person = _person(store, aliases=["Anita"], tags=[TAG])
    person.name, person.aliases = "Ana G.", ["Ana García", "Anita"]
    store.save_entity(person)
    # The tag has its own name already.
    assert sorted(store.get_aliases(TAG)) == ["Ana G.", "Anita"]


def test_the_name_of_the_person_can_be_removed_from_the_tag(store):
    person = _person(store, aliases=["Nita"], tags=[OTHER_TAG])
    assert store.set_aliases(OTHER_TAG, ["Nita"]) == ["Nita"]
    person = store.get_entity(person.id)
    assert person.name == "Ana García" and person.aliases == ["Nita"]
    person.kind = "person"
    store.save_entity(person)
    assert store.get_aliases(OTHER_TAG) == ["Nita"]


def test_a_name_with_a_separator_stays_in_the_person(store):
    person = _person(store, aliases=["García, Ana", "Anita"], tags=[TAG])
    assert store.get_aliases(TAG) == ["Anita"]
    store.set_aliases(TAG, ["Anita", "Nita"])
    assert sorted(store.get_entity(person.id).aliases) == [
        "Anita", "García, Ana", "Nita"]


def test_a_tag_of_two_people_does_not_mix_their_names(store):
    store.set_aliases("Person/Twins", ["The twins"])
    ana = _person(store, aliases=["Anita"], tags=["Person/Twins"])
    assert ana.aliases == ["Anita", "The twins"]
    bea = _person(store, "Bea García", ["Beita"], tags=["Person/Twins"])
    assert bea.aliases == ["Beita"]
    ana.aliases.append("Nita")
    store.save_entity(ana)
    store.set_aliases("Person/Twins", ["The sisters"])
    assert store.get_aliases("Person/Twins") == ["The sisters"]
    assert store.get_entity(ana.id).aliases == ["Anita", "The twins", "Nita"]
    assert store.get_entity(bea.id).aliases == ["Beita"]


def test_joining_people_joins_the_names_of_their_tags(store):
    ana = _person(store, aliases=["Anita"], tags=[TAG])
    nita = _person(store, "Nita", ["Ana G."], tags=["People/Nita"])
    person = store.merge_entities(ana, [nita])
    assert person.aliases == ["Anita", "Nita", "Ana G."]
    assert store.get_aliases(TAG) == ["Anita", "Nita", "Ana G."]
    assert sorted(store.get_aliases("People/Nita")) == [
        "Ana G.", "Ana García", "Anita"]


def test_an_album_shares_nothing(store):
    album = store.save_entity(Entity(
        id="a:x", name="Songs", kind="album", artist="Ana García",
        aliases=["Canciones"], tags=["Music/Songs"]))
    store.set_aliases("Music/Songs", ["Tunes"])
    store.save_entity(album)
    assert store.get_aliases("Music/Songs") == ["Tunes"]
    assert store.get_entity(album.id).aliases == ["Canciones"]


# --- Names imported from Wikidata ---


def _identified(store, names, aliases=(), tags=(TAG,)):
    """Store a person with names from Wikidata and link some tags."""
    person = implicit_person("Ana García")
    person.aliases, person.imported = list(aliases), {"wikidata": list(names)}
    person = store.save_entity(person)
    for tag in tags:
        person = store.link_tag(person, tag)
    return person


def test_the_imported_names_are_aliases_of_the_tag(store):
    person = _identified(store, ["Ana G.", "García, Ana"], ["Anita"])
    assert store.get_aliases(TAG) == ["Anita", "Ana G."]
    # The person keeps them apart, whatever is changed in the tag.
    store.set_aliases(TAG, ["Ana G.", "Anita", "Nita"])
    stored = store.get_entity(person.id)
    assert stored.aliases == ["Anita", "Nita"]
    assert stored.imported == {"wikidata": ["Ana G.", "García, Ana"]}
    assert store.get_aliases(TAG) == ["Ana G.", "Anita", "Nita"]


def test_importing_again_replaces_the_names_in_the_tag(store):
    person = _identified(store, ["Ana G."], ["Anita"])
    person.imported = {"wikidata": ["Ana Gª"]}
    store.save_entity(person)
    assert store.get_aliases(TAG) == ["Anita", "Ana Gª"]
    assert store.get_entity(person.id).aliases == ["Anita"]


def test_an_alias_of_the_user_is_kept_when_the_import_loses_it(store):
    store.set_aliases(TAG, ["Ana G."])
    person = _identified(store, ["Ana G.", "Anne"])
    assert person.aliases == ["Ana G."]  # The user wrote it in the tag.
    person.imported = {}
    store.save_entity(person)
    assert store.get_aliases(TAG) == ["Ana G."]


def test_removing_or_marking_an_imported_name_in_the_tag(store):
    person = _identified(store, ["Ana G.", "Anne"])
    store.set_aliases(TAG, ["Ana G."])
    assert store.get_entity(person.id).imported == {"wikidata": ["Ana G."]}
    store.set_real_name(TAG, "Ana G.")
    stored = store.get_entity(person.id)
    assert stored.real == "Ana G." and stored.aliases == ["Ana G."]


@pytest.mark.parametrize("leave", ["unlink", "forget", "edit"])
def test_a_tag_no_longer_linked_loses_the_imported_names(store, leave):
    person = _identified(store, ["Ana G."], ["Anita"])
    if leave == "unlink":
        store.unlink_tag(person, TAG)
    elif leave == "forget":
        store.delete_entity(person.id)
    else:
        person.tags = []
        store.save_entity(person)
    assert store.get_aliases(TAG) == ["Anita"]
    if leave != "forget":
        # Linking it again does not make them aliases of the user.
        assert store.link_tag(person, TAG).aliases == ["Anita"]
        assert store.get_aliases(TAG) == ["Anita", "Ana G."]


def test_joining_people_keeps_the_imported_names_apart(store):
    other = _identified(store, ["Ana G."], ["Anita"])
    person = store.merge_entities(_person(store, "Nita"), [other])
    assert person.aliases == ["Ana García", "Anita"]
    assert person.imported == {"wikidata": ["Ana G."]}
    assert sorted(store.get_aliases(TAG)) == ["Ana G.", "Anita", "Nita"]


def test_restoring_a_person_without_import_cleans_the_tag(store, tmp_path):
    person = _person(store, tags=[TAG])
    path = str(tmp_path / "b.tar.gz")
    write_backup(path, store.read_all())
    person.imported = {"wikidata": ["Ana G."]}
    store.save_entity(person)
    assert store.get_aliases(TAG) == ["Ana G."]
    restore_backup(store, read_backup(path))
    assert store.get_entity(person.id).names() == ["Ana García"]
    assert store.get_aliases(TAG) == []
    # And with it, they are still apart.
    store.save_entity(person)
    write_backup(path, store.read_all())
    empty = TagInformationStore(str(tmp_path / "empty"))
    restore_backup(empty, read_backup(path))
    assert empty.get_entity(person.id) == store.get_entity(person.id)
    assert empty.get_aliases(TAG) == ["Ana G."]


# --- Renaming and joining tags ---


def test_renaming_a_tag_gives_the_old_name_to_the_person(store):
    person = _person(store, tags=[TAG])
    store.rename_tag_prefix(TAG, "Person/Ana G.", keep_old_name=True)
    assert store.get_aliases("Person/Ana G.") == ["Ana García"]
    store.rename_tag_prefix("Person/Ana G.", "Person/Anita", keep_old_name=True)
    person = store.get_entity(person.id)
    assert person.tags == ["Person/Anita"] and person.aliases == ["Ana G."]
    assert store.get_aliases("Person/Anita") == ["Ana García", "Ana G."]


def test_renaming_a_tag_without_keeping_its_name_adds_no_alias(store):
    person = _person(store, tags=[TAG])
    store.rename_tag_prefix(TAG, "Person/Ana G.")
    assert store.all_aliases() == {}
    assert store.get_entity(person.id).aliases == []


def test_an_alias_used_as_the_name_of_the_tag_stays_in_the_person(store):
    person = _person(store, aliases=["Anita", "Nita"], tags=[TAG])
    store.rename_tag_prefix(TAG, "Person/Anita", keep_old_name=True)
    assert sorted(store.get_entity(person.id).aliases) == ["Anita", "Nita"]
    assert sorted(store.get_aliases("Person/Anita")) == ["Ana García", "Nita"]
    # It is an alias again when the tag has another name.
    store.rename_tag_prefix("Person/Anita", TAG)
    assert sorted(store.get_aliases(TAG)) == ["Anita", "Nita"]


def test_renaming_a_level_keeps_the_names_of_the_tags_below(store):
    people = [_person(store, name, [f"{name} alias"], tags=[f"Person/{name}"])
              for name in ("Ana", "Bea")]
    store.rename_tag_prefix("Person", "People")
    for person in people:
        stored = store.get_entity(person.id)
        assert stored.tags == [f"People/{person.name}"]
        assert stored.aliases == store.get_aliases(stored.tags[0]) == [
            f"{person.name} alias"]


def test_joining_tags_gives_the_person_the_names_of_both(store):
    store.set_aliases("People/Anita", ["Nita"])
    person = _person(store, aliases=["Ana G."], tags=[TAG])
    store.merge_tag("People/Anita", TAG)
    assert store.get_aliases(TAG) == ["Ana G.", "Nita", "Anita"]
    assert store.get_entity(person.id).aliases == ["Ana G.", "Nita", "Anita"]


# --- Other windows, undoing and what was written before ---


def test_what_another_window_changed_is_kept_when_editing_a_tag(store):
    from bagheerainfo.gui.card import TagSubject

    person = _person(store, aliases=["Anita", "Nita"], tags=[TAG])
    subject = TagSubject(store, TAG)
    assert subject.get_aliases() == ["Anita", "Nita"]
    # The person gets an alias, loses another and is marked meanwhile.
    person.aliases, person.real = ["Nita", "Ana G."], "Ana G."
    store.save_entity(person)
    assert subject.set_aliases(["Anita", "Nita", "Typed"], None) == [
        "Nita", "Typed", "Ana G."]
    stored = store.get_entity(person.id)
    assert stored.aliases == ["Nita", "Typed", "Ana G."]
    assert stored.real == store.get_real_name(TAG) == "Ana G."
    # And now what the user removes is removed.
    assert subject.set_aliases(["Typed"], "Typed") == ["Typed"]
    assert store.get_entity(person.id).aliases == ["Typed"]
    assert store.get_entity(person.id).real == "Typed"


def test_undoing_an_action_gives_the_tag_its_aliases_back(store):
    store.set_aliases(TAG, ["Nita"])
    person = _person(store, aliases=["Anita"])
    before = store.snapshot_entities()
    store.link_tag(person, TAG)
    changes = entity_changes(before, store.snapshot_entities())
    assert set(changes) == {"entities", "aliases"}
    store.put_entity_changes(changes, undo=True)
    assert store.snapshot_entities() == before
    store.put_entity_changes(changes)
    assert store.get_aliases(TAG) == ["Anita", "Nita"]


def test_what_was_linked_before_is_shared_once(tmp_path):
    path = str(tmp_path / "store")
    store = TagInformationStore(path)
    ana = Entity("1" * 32, "Ana García", aliases=["Anita"], tags=[TAG])
    bea = Entity("2" * 32, "Bea García", tags=["Person/Bea"])
    _put_raw(store, ana, {TAG: (["Nita"], "Nita")})
    _put_raw(store, bea)
    with store.env.begin(write=True) as txn:
        assert txn.delete(store_module._MIGRATION_SHARED_NAMES)
    generation = store.generation()
    store.env.close()

    store = TagInformationStore(path)
    assert store.generation() == generation + 1
    assert store.get_entity(ana.id).aliases == ["Anita", "Nita"]
    assert store.get_entity(ana.id).real == "Nita"
    assert store.all_aliases() == {
        TAG: (["Anita", "Nita"], "Nita"), "Person/Bea": (["Bea García"], None)}
    # Later it is the user who decides, and opening it writes nothing.
    store.set_aliases("Person/Bea", [])
    generation = store.generation()
    store.env.close()
    store = TagInformationStore(path)
    assert store.get_aliases("Person/Bea") == []
    assert store.generation() == generation
    store.env.close()


def test_a_store_that_cannot_be_written_is_opened(tmp_path, monkeypatch):
    def full(*_args, **_kwargs):
        raise lmdb.MapFullError("full")

    monkeypatch.setattr(TagInformationStore, "_share_all_names_locked", full)
    store = TagInformationStore(str(tmp_path / "store"))
    assert store.all_aliases() == {}


def test_a_backup_made_before_is_joined_when_restored(store, tmp_path):
    ana = Entity("1" * 32, "Ana García", aliases=["Anita"], tags=[TAG])
    long_tag = Entity("2" * 32, "Bea García", aliases=["Beita"],
                      tags=["Person/" + "x" * 600])
    _put_raw(store, ana, {TAG: (["Nita"], None)})
    _put_raw(store, long_tag)
    path = str(tmp_path / "b.tar.gz")
    write_backup(path, store.read_all())
    for target in (store, TagInformationStore(str(tmp_path / "empty"))):
        restore_backup(target, read_backup(path), remove_others=True)
        assert sorted(target.get_aliases(TAG)) == ["Anita", "Nita"]
        assert sorted(target.get_entity(ana.id).aliases) == ["Anita", "Nita"]
        assert target.get_entity(long_tag.id) == long_tag


def test_the_aliases_left_in_a_missing_tag_are_not_a_problem(store):
    person = _person(store, aliases=["Anita"], tags=[TAG])
    store.set_aliases("Person/Gone", ["Nobody"])

    def codes():
        entities, credits = store.entity_records()
        index = EntityIndex(entities, credits, store.alias_index())
        return [(problem.code, problem.subject) for problem in find_problems(
            Catalog(Harvest(), index), store.alias_index(), None, ["Travel"])]

    assert codes() == [("missing_tag", TAG), ("alias_without_tag", "Person/Gone")]
    store.unlink_tag(person, TAG)
    assert codes() == [("alias_without_tag", "Person/Gone")]
