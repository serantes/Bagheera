"""Tests for the names, entities and entity operations of bagheerainfo."""
import pytest

from bagheerainfo.core.catalog import Harvest
from bagheerainfo.core.entities import (
    Entity, EntityIndex, album_key, decode_entity, implicit_person)
from bagheerainfo.core.names import (
    is_ignored_name, name_key, split_credits, variant_keys)
from bagheerainfo.core.store import (
    TagInformationConflict, TagInformationStore, entity_changes)


def test_name_key_folds_letters_without_decomposition():
    assert name_key("Stanisław Lem") == name_key("Stanislaw Lem")
    assert name_key("TARO  YAMADA") == name_key("Taro Yamada")
    assert name_key("Philip José Farmer") == name_key("Philip Jose Farmer")
    assert name_key("J.R.R. Tolkien") != name_key("J. R. R. Tolkien")


def test_variant_keys_join_spellings_of_one_name():
    assert variant_keys("J.R.R. Tolkien") & variant_keys("J. R. R. Tolkien")
    assert "dean koontz" in variant_keys("Dean R. Koontz")
    assert variant_keys("Clarke, Arthur C.") & variant_keys("Arthur C. Clarke")
    assert "walter m miller" in variant_keys("Walter M. Miller Jr.")
    # A name of initials only keeps its words.
    assert variant_keys("J. R. R. Tolkien") == {"j r r tolkien"}
    assert "yamada taro" in variant_keys("Taro Yamada", eastern=True)
    assert "yamada taro" not in variant_keys("Taro Yamada")


def test_split_credits_by_kind_of_property():
    assert split_credits("Arthur C. Clarke & Gentry Lee", "Author") == [
        "Arthur C. Clarke", "Gentry Lee"]
    assert split_credits("Simon & Garfunkel", "Artist") == ["Simon & Garfunkel"]
    assert split_credits("Black Street feat. Dr Dree", "Artist") == [
        "Black Street", "Dr Dree"]
    assert split_credits("A; B", "Composer") == ["A", "B"]
    assert split_credits("Discovery & Co", "Album") == ["Discovery & Co"]
    assert split_credits("  ", "Author") == []


def test_ignored_names():
    assert is_ignored_name("AA. VV.")
    assert is_ignored_name("VV.AA")
    assert is_ignored_name("Various Artists")
    assert is_ignored_name("...")
    assert not is_ignored_name("Anónimo")


def test_entity_record_round_trip():
    entity = Entity(id="abc", name="Dean R. Koontz", kind="person",
                    real="Dean Ray Koontz", aliases=["Dean Koontz"],
                    imported={"wikidata": ["Dean Ray Koontz", "Leigh Nichols"]},
                    ids={"wikidata": "Q1"}, info="doc", tags=["People/Dean"])
    decoded = decode_entity("abc", entity.encode())
    assert decoded == entity
    assert decoded.names() == ["Dean R. Koontz", "Dean Ray Koontz",
                               "Dean Koontz", "Leigh Nichols"]
    assert decode_entity("x", b"not json") is None


def test_index_resolves_names_and_credits():
    koontz = Entity(id="k", name="Dean R. Koontz", aliases=["Dean Koontz"])
    williams = Entity(id="w", name="John Williams", roles=["Composer"])
    index = EntityIndex(
        [koontz, williams],
        credits={name_key("Arkadi y Boris Strugatski"): (
            "Arkadi y Boris Strugatski",
            ["Arkadi Strugatski", "Boris Strugatski"])})

    assert index.resolve_name("dean koontz", "Author") == [koontz]
    # A name of nobody stored is its implicit entity.
    implicit = index.resolve_name("Richard Wagner", "Author")[0]
    assert not implicit.stored
    assert implicit.id == index.resolve_name("RICHARD WAGNER", "Composer")[0].id
    # Entities limited to some properties.
    assert index.resolve_name("John Williams", "Composer") == [williams]
    assert not index.resolve_name("John Williams", "Artist")[0].stored
    # Credits replace the default split; ignored names go.
    assert index.credited_names("Arkadi y Boris Strugatski", "Author") == [
        "Arkadi Strugatski", "Boris Strugatski"]
    assert index.credited_names("AA. VV. & Isaac Asimov", "Author") == [
        "Isaac Asimov"]
    assert [entity.id for _name, entity in index.resolve_value(
        "Dean Koontz & Richard Wagner", "Author")] == [
        "k", implicit_person("Richard Wagner").id]
    assert index.stored_for_variant("Koontz, Dean R.") == [koontz]


def test_index_names_of_linked_tags_and_albums():
    class Aliases:
        @staticmethod
        def aliases(tag):
            return ["Anita"] if tag == "People/Ana García" else []

    ana = Entity(id="a", name="Ana G.", tags=["People/Ana García"])
    album = Entity(id="d", name="Discovery", kind="album", artist="Daft Punk",
                   aliases=["ディスカバリー"])
    index = EntityIndex([ana, album], alias_index=Aliases())
    assert index.resolve_name("Anita")[0] is ana
    assert index.resolve_name("Ana García")[0] is ana
    assert index.entities_for_tag("People/Ana García") == [ana]
    assert index.resolve_album("discovery", "DAFT PUNK") is album
    assert index.resolve_album("ディスカバリー", "Daft Punk") is album
    other = index.resolve_album("Discovery", "Mike Oldfield")
    assert not other.stored and other.is_album
    assert index.albums_for_title("Discovery") == [album]
    assert album_key("A", None, "/m/a") != album_key("A", None, "/m/b")


@pytest.fixture
def store(tmp_path):
    return TagInformationStore(str(tmp_path / "info"))


def test_generation_rises_with_every_write(store):
    start = store.generation()
    store.set_aliases("People/Ana", ["Anita"])
    assert store.generation() == start + 1
    store.save_template("T", "x")
    assert store.generation() == start + 2
    # A failed write does not change it.
    with pytest.raises(ValueError):
        store.set_aliases("People/Ana", ["Anita"], real_name="Nobody")
    assert store.generation() == start + 2


def test_alias_index_follows_other_processes(store, tmp_path):
    store.set_aliases("People/Ana", ["Anita"])
    assert store.alias_index().aliases("People/Ana") == ["Anita"]
    # Another process writing: simulated by a raw write to the database.
    with store._write(db=store.aliases_db) as txn:
        txn.put(b"People/Ana", b'{"aliases": ["Ani"]}')
    assert store.alias_index().aliases("People/Ana") == ["Ani"]


def test_save_entity_assigns_identifier_and_cleans(store):
    entity = store.save_entity(Entity(
        id="n:dean", name=" Dean R.  Koontz ",
        aliases=["Dean Koontz", "dean r. koontz", ""], real="dean koontz"))
    assert entity.stored and len(entity.id) == 32
    assert entity.name == "Dean R. Koontz"
    assert entity.aliases == ["Dean Koontz"]
    assert entity.real == "Dean Koontz"
    entities, _credits = store.entity_records()
    assert entities == [entity]
    with pytest.raises(ValueError):
        store.save_entity(Entity(id="n:x", name=" "))


def test_entity_cards_are_shared_and_cleaned(store):
    entity = store.save_entity_info(implicit_person("Arthur C. Clarke"), "# AC")
    assert entity.stored and store.get_entity_info(entity) == "# AC"
    store.save_info("People/Other", "# other")
    entity = store.associate_entity_info(entity, "People/Other")
    assert store.get_entity_info(entity) == "# other"
    # The entity's old document was dropped; deleting the tag keeps the
    # document the entity still uses.
    assert store.delete_tag("People/Other")
    assert store.get_entity_info(entity) == "# other"
    entity = store.delete_entity_info(entity)
    assert entity.info is None
    with store.env.begin(db=store.information_db) as txn:
        assert txn.stat()["entries"] == 0


def test_link_tag_card_rules(store):
    store.save_info("People/Ana", "# tag")
    entity = store.save_entity_info(implicit_person("Ana"), "# entity")
    with pytest.raises(TagInformationConflict):
        store.link_tag(entity, "People/Ana")
    entity = store.link_tag(entity, "People/Ana", information="join")
    assert entity.tags == ["People/Ana"]
    assert store.get_info("People/Ana") == "# tag\n\n---\n\n# entity"
    assert store.get_entity_info(entity) == store.get_info("People/Ana")

    other = store.save_entity_info(implicit_person("Bea"), "# bea")
    other = store.link_tag(other, "People/Bea")
    assert store.get_info("People/Bea") == "# bea"

    # Renaming the tag renames the link.
    store.rename_tag_prefix("People", "Persons")
    assert store.get_entity(entity.id).tags == ["Persons/Ana"]
    entity = store.unlink_tag(store.get_entity(entity.id), "Persons/Ana")
    assert entity.tags == []


def test_card_made_after_linking_is_shared(store):
    ana = store.link_tag(implicit_person("Ana"), "People/Ana")
    assert not store.has_info("People/Ana")
    ana = store.save_entity_info(ana, "# ana")
    assert store.get_info("People/Ana") == "# ana"

    store.save_info("People/Other", "# other")
    ana = store.associate_entity_info(ana, "People/Other")
    assert store.get_info("People/Ana") == "# other"

    bea = store.link_tag(implicit_person("Bea"), "People/Bea")
    store.save_info("People/Bea", "# bea")
    assert store.get_entity_info(store.get_entity(bea.id)) == "# bea"
    store.associate("People/Bea", "People/Other")
    assert store.get_entity_info(store.get_entity(bea.id)) == "# other"


def test_different_card_of_a_linked_tag_is_kept(store):
    ana = store.save_entity_info(implicit_person("Ana"), "# ana")
    store.save_info("People/Ana", "# tag")
    ana.tags = ["People/Ana"]
    ana = store.save_entity(ana)
    store.save_entity_info(ana, "# ana 2")
    assert store.get_info("People/Ana") == "# tag"


def test_merge_entities_shares_the_card_with_the_tags(store):
    target = store.link_tag(implicit_person("Ana"), "People/Ana")
    source = store.save_entity_info(implicit_person("Anita"), "# a")
    target = store.merge_entities(target, [source])
    assert store.get_info("People/Ana") == "# a"
    other = store.save_entity_info(implicit_person("Anna"), "# b")
    other = store.link_tag(other, "People/Anna")
    target = store.merge_entities(target, [other])
    assert store.get_info("People/Anna") == store.get_entity_info(target)
    assert store.get_info("People/Anna") == store.get_info("People/Ana")


def test_merge_entities_joins_names_and_cards(store):
    target = store.save_entity_info(implicit_person("Dean R. Koontz"), "# a")
    source = store.save_entity_info(
        Entity(id="n:x", name="Dean Koontz", ids={"isfdb": "1"}), "# b")
    merged = store.merge_entities(
        target, [source, implicit_person("Koontz, Dean")])
    assert merged.id == target.id
    assert merged.aliases == ["Dean Koontz", "Koontz, Dean"]
    assert merged.ids == {"isfdb": "1"}
    assert store.get_entity(source.id) is None
    assert store.get_entity_info(merged) == "# a\n\n---\n\n# b"


def test_credits_and_snapshots(store):
    store.set_credit("Arkadi y Boris Strugatski", ["Arkadi S.", "Boris S."])
    store.set_credit("AA. VV.", [])
    snapshot = store.snapshot_entities()
    store.save_entity(implicit_person("Someone"))
    store.set_credit("AA. VV.", None)
    _entities, credits = store.entity_records()
    assert list(credits.values()) == [
        ("Arkadi y Boris Strugatski", ["Arkadi S.", "Boris S."])]
    changes = entity_changes(snapshot, store.snapshot_entities())
    store.put_entity_changes(changes, undo=True)
    entities, credits = store.entity_records()
    assert entities == []
    assert credits[name_key("AA. VV.")] == ("AA. VV.", [])


def test_entities_are_compared_by_their_values():
    entity = Entity("a", "Ana G.", aliases=["Ana"])
    assert entity == Entity(id="a", name="Ana G.", aliases=["Ana"])
    assert entity != Entity("a", "Ana G.") and entity != "a"
    assert entity != Harvest()
    # Nothing is shared by those made without values.
    assert Entity("a", "A").tags is not Entity("b", "B").tags
    assert Harvest().values is not Harvest().values
    with pytest.raises(TypeError):
        hash(entity)
    assert repr(Harvest(created=1.0)) == (
        "Harvest(values={}, albums=[], tags={}, kinds={}, index_mtime=0.0,"
        " created=1.0)")


def test_a_copy_of_an_entity_shares_nothing_with_it():
    entity = Entity("a", "Ana G.", "person", "Ana García", ["Ana"],
                    {"wikidata": ["A. G."]}, {"wikidata": "Q1"}, "card",
                    ["People/Ana"], ["Author"], "Queen", "/music", "A writer")
    copy = entity.copy()
    assert copy == entity and copy.to_record() == entity.to_record()
    copy.aliases.append("x")
    copy.imported["wikidata"].append("x")
    copy.ids["isfdb"] = "1"
    copy.tags.append("x")
    copy.roles.append("Artist")
    assert entity == Entity(
        "a", "Ana G.", "person", "Ana García", ["Ana"],
        {"wikidata": ["A. G."]}, {"wikidata": "Q1"}, "card", ["People/Ana"],
        ["Author"], "Queen", "/music", "A writer")
