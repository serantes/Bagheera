"""Integrity of the names: each contradiction is found, and only those."""
import pytest

from bagheerainfo.core import store as store_module
from bagheerainfo.core.catalog import Catalog, Harvest
from bagheerainfo.core.entities import Entity, EntityIndex, encode_credit
from bagheerainfo.core.integrity import PROBLEM_SEVERITIES, find_problems
from bagheerainfo.core.wikidata import WikidataItem, apply_item

NEW = "n:"  # Identifier of an entity not stored yet.


@pytest.fixture
def store(tmp_path):
    store = store_module.TagInformationStore(str(tmp_path / "info"))
    yield store
    store.env.close()


def _problems(store, authors=(), artists=(), tags=()):
    harvest = Harvest(
        values={"Author": {value: [number] for number, value in enumerate(authors)},
                "Artist": {value: [100 + number]
                           for number, value in enumerate(artists)}},
        tags={tag: [200] for tag in tags})
    entities, credits = store.entity_records()
    aliases = store.alias_index()
    catalog = Catalog(harvest, EntityIndex(entities, credits, aliases))
    return find_problems(catalog, aliases, store.check_records(), set(tags))


def _codes(problems):
    return [problem.code for problem in problems]


def _save(store, name, **values):
    return store.save_entity(Entity(id=NEW, name=name, **values))


def test_consistent_names_have_no_problems(store):
    clarke = _save(store, "Arthur C. Clarke", kind="person",
                   aliases=["Arthur Clarke"],
                   imported={"wikidata": ["Charles Willis"]},
                   ids={"wikidata": "Q47087"})
    store.link_tag(clarke, "People/Clarke")
    store.save_info("People/Clarke", "# Clarke")
    store.set_aliases("People", ["Gente"])
    store.set_credit("Clarke y Lee", ["Arthur C. Clarke", "Gentry Lee"])
    # A group keeps its name as a musician, and it is split as an author.
    _save(store, "Simon & Garfunkel", kind="group")
    assert _problems(store, ["Clarke y Lee", "Simon & Garfunkel"],
                     ["Simon & Garfunkel"], ["People/Clarke"]) == []


def test_an_imported_name_of_somebody_else(store):
    king = _save(store, "Stephen King", imported={"wikidata": ["Richard Bachman"]})
    other = _save(store, "Richard Bachman")
    [problem] = _problems(store, ["Stephen King"])
    assert problem.code == "shared_name" and problem.severity == "error"
    assert set(problem.entity_ids) == {king.id, other.id}
    assert problem.names == ("Richard Bachman",)
    # Only the one that does not have it as its own name can lose it.
    assert [(fix.action, fix.entity_id) for fix in problem.fixes] == [
        ("join", None), ("remove_name", king.id)]
    king.remove_name("richard bachman")
    store.save_entity(king)
    assert _problems(store) == []


def test_homonyms_of_different_properties_are_not_a_problem(store):
    _save(store, "John Williams", roles=["Author"])
    _save(store, "John Williams", roles=["Composer"])
    assert _problems(store) == []


def test_the_same_item_or_tag_is_told_once(store):
    for name in ("Mark Twain", "Samuel Clemens"):
        _save(store, name, aliases=["Clemens, Samuel"], ids={"wikidata": "Q7245"})
    assert _codes(_problems(store)) == ["same_wikidata"]
    for name in ("Ana", "Anita"):
        _save(store, name, tags=["People/Ana"])
    problems = _problems(store, tags=["People/Ana"])
    assert _codes(problems) == ["same_wikidata", "shared_tag"]


def test_names_of_split_and_ignored_values(store):
    leftover = _save(store, "Nadal y Carlin", kind="person")
    alias = _save(store, "Gentry Lee", aliases=["Clarke & Lee"])
    ignored = _save(store, "Anónimo", aliases=["Anon"])
    store.set_credit("Nadal y Carlin", ["Rafael Nadal", "John Carlin"])
    store.set_credit("Anónimo", [])
    problems = {problem.entity_ids[0]: problem for problem in _problems(
        store, ["Nadal y Carlin", "Clarke & Lee", "Anónimo"])}
    assert {problem.code for problem in problems.values()} == {"split_name"}
    assert problems[leftover.id].fixes[0].action == "delete_entity"
    assert problems[alias.id].fixes[0].action == "remove_name"
    assert problems[alias.id].names == ("Clarke", "Lee")
    assert problems[ignored.id].fixes == () and problems[ignored.id].names == ()


def test_contradictory_splits(store):
    store.set_credit("Ana Ruiz y Eva Sanz con Luis Mora",
                     ["Ana Ruiz y Eva Sanz", "Luis Mora"])
    store.set_credit("Ana Ruiz y Eva Sanz", ["Ana Ruiz", "Eva Sanz"])
    store.set_credit("Julio Verne", ["Pedro Calvo"])
    store.set_credit("Nobody Has This", ["Nobody", "Has This"])
    _save(store, "Paul French", aliases=["Isaac Asimov"])
    store.set_credit("French/Asimov", ["Paul French", "Isaac Asimov"])
    with store.env.begin(write=True, db=store.credits_db) as txn:
        txn.put(b"old key", encode_credit("Uno y Dos", ["Uno", "Dos"]))
    problems = {problem.code: problem for problem in _problems(store, [
        "Ana Ruiz y Eva Sanz con Luis Mora", "Ana Ruiz y Eva Sanz",
        "Julio Verne", "French/Asimov"])}
    assert set(problems) == {"split_chain", "split_unrelated", "unused_split",
                             "split_same_entity", "split_key"}
    assert problems["split_chain"].fixes[0].names == (
        "Ana Ruiz", "Eva Sanz", "Luis Mora")
    assert problems["split_unrelated"].names == ("Pedro Calvo",)
    key, *names = problems["split_key"].fixes[0].names
    store.move_credit(key, "Uno y Dos", names)
    _entities, credits = store.entity_records()
    assert credits["uno y dos"] == ("Uno y Dos", ["Uno", "Dos"])
    assert "old key" not in credits


def test_a_letter_wrong_in_a_split(store):
    store.set_credit("Esteban Matin y Ana Ruiz", ["Esteban Matin", "Ana Ruiz"])
    problems = _problems(store, [
        "Esteban Matin y Ana Ruiz", "Esteban Martin", "Eva Ruiz"])
    # "Eva Ruiz" differs from "Ana Ruiz" in more, and is too short.
    assert _codes(problems) == ["similar_name"]
    assert problems[0].names == ("Esteban Matin", "Esteban Martin")


def test_short_names_of_wikidata_only_with_files(store):
    utada = _save(store, "Hikaru Utada", imported={"wikidata": ["Utada", "Hikki"]})
    [problem] = _problems(store, artists=["Hikaru Utada", "UTADA"])
    assert problem.code == "short_imported_name" and problem.names == ("UTADA",)
    utada.aliases = ["Utada"]  # The user says it is hers.
    store.save_entity(utada)
    assert _problems(store, artists=["Hikaru Utada", "UTADA"]) == []


def test_tags_and_cards(store):
    ana = _save(store, "Ana", tags=["People/Ana", "People/Gone"])
    store.save_entity_info(ana, "Her card")
    store.save_info("Places/Madrid", "Madrid")
    store.set_aliases("Old/Tag", ["Alias"])
    _save(store, "Eva", info="nothing")
    with store.env.begin(write=True) as txn:
        txn.put(b"People/Ana", txn.get(b"Places/Madrid", db=store.tags_db),
                db=store.tags_db)
        txn.put(b"lost", b"# A lost card\ntext", db=store.information_db)
        txn.put(b"broken", b"{", db=store.entities_db)
    problems = {problem.code: problem for problem in _problems(
        store, tags=["People/Ana", "Places/Madrid"])}
    assert set(problems) == {"unreadable_record", "different_cards", "missing_card",
                             "missing_tag", "alias_without_tag", "unused_card"}
    assert problems["unreadable_record"].subject == "broken"
    assert problems["different_cards"].subject == "People/Ana"
    assert problems["missing_tag"].subject == "People/Gone"
    assert problems["unused_card"].names == ("A lost card",)


def test_wikidata_does_not_turn_a_person_into_an_album(store):
    entity = apply_item(Entity(id=NEW, name="Nevermind"),
                        WikidataItem(id="Q1", kind="album"))
    assert entity.kind == ""
    # One turned before: its files are in the lists of people.
    _save(store, "Nevermind", kind="album")
    [problem] = _problems(store, artists=["Nevermind"])
    assert problem.code == "lost_album"


def test_another_item_replaces_the_data_of_the_wrong_one():
    entity = Entity(id=NEW, name="John Williams")
    apply_item(entity, WikidataItem(
        id="Q1", description="guitarist", names=["John C. Williams"],
        ids={"isfdb": "5", "imdb": "nm1"}))
    apply_item(entity, WikidataItem(id="Q2", ids={"imdb": "nm2"}))
    assert entity.ids == {"wikidata": "Q2", "imdb": "nm2"}
    assert entity.description is None and entity.imported_names() == []


def test_the_key_of_a_problem_changes_with_its_names(store):
    king = _save(store, "Stephen King", aliases=["Bachman"])
    _save(store, "Richard Bachman", aliases=["Bachman", "R. B."])
    [first] = _problems(store)
    assert _problems(store)[0].key == first.key
    king.aliases = ["Bachman", "R. B."]
    store.save_entity(king)
    [second] = _problems(store)
    assert second.entity_ids == first.entity_ids and second.key != first.key


def test_every_problem_has_texts():
    from bagheeramanager.gui.integrity_dialog import (
        problem_explanation, problem_title)
    for code in PROBLEM_SEVERITIES:
        assert problem_title(code) and problem_explanation(code)
