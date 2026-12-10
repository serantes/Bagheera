"""Tests for the names of people and albums in Bagheera Search."""
import pytest

from bagheerainfo.core.catalog import AlbumOccurrence, Catalog, Harvest
from bagheerainfo.core.entities import Entity, EntityIndex
from bagheerainfo.core import store as store_module
from bagheerasearch.core.search_lib.search import (
    BagheeraSearcher, _having_filter)
from bagheerasearch.tools.entity_tools import (
    add_entity_names, album_query, entity_query, expand_entity_terms,
    load_entity_catalog, load_entity_index, mentions_entities)


def _harvest():
    return Harvest(
        values={
            "Author": {
                "Arthur C. Clarke": [1, 2],
                "Arthur C. Clarke & Gentry Lee": [3],
                "Stanisław Lem": [4],
                "Stanislaw Lem": [5],
            },
            "Artist": {"Queen": [10, 11], "Freddie Mercury": [12]},
            "Composer": {"Freddie Mercury": [10]},
        },
        albums=[AlbumOccurrence(title="A Kind of Magic", artist="Queen",
                                artist_role="AlbumArtist", files=[10, 11])],
        tags={"People/Clarke": 7})


def _clarke():
    return Entity(id="c1", name="Arthur C. Clarke", kind="person",
                  aliases=["Arthur Clarke"], tags=["People/Clarke"])


def test_expansion_uses_the_spellings_found_in_each_property():
    catalog = Catalog(_harvest(), EntityIndex([_clarke()]))
    expanded = expand_entity_terms('author:"Arthur Clarke"', None, catalog)
    # A name is looked for by its words: those of "Arthur Clarke" are in
    # "Arthur C. Clarke" and "Arthur C. Clarke & Gentry Lee".
    assert expanded == '(author:"Arthur Clarke" OR (author:"Arthur" AND author:"Clarke"))'
    # Baloo finds "ł" only as "ł".
    assert expand_entity_terms('author:"Stanislaw Lem"', None, catalog) == (
        '(author:"Stanislaw Lem" OR (author:"Stanislaw" AND author:"Lem") OR '
        '(author:"Stanisław" AND author:"Lem"))')
    # A word written is not repeated.
    assert expand_entity_terms('artist:Queen', None, catalog) == 'artist:Queen'


def test_person_and_musician_look_in_several_properties():
    catalog = Catalog(_harvest(), EntityIndex([_clarke()]))
    assert expand_entity_terms('musician:"Freddie Mercury"', None, catalog) == (
        '((artist:"Freddie" AND artist:"Mercury") OR '
        '(composer:"Freddie" AND composer:"Mercury"))')
    assert expand_entity_terms("person:'Arthur Clarke'", None, catalog) == (
        '((author:"Arthur" AND author:"Clarke") OR tags="People/Clarke")')
    # Without entities, person looks for the text in every person property.
    expanded = expand_entity_terms("person:Nobody AND type:audio", None)
    assert expanded.startswith('(author:"Nobody" OR artist:"Nobody"')
    assert expanded.endswith(' OR conductor:"Nobody") AND type:audio')


def test_expansion_without_harvest_uses_stored_names():
    index = EntityIndex([_clarke()])
    assert expand_entity_terms("author='Arthur Clarke'", index) == (
        '(author=\'Arthur Clarke\' OR (author="Arthur" AND author="Clarke"))')
    # Quoted texts are left alone, and unknown names stay as written.
    query = 'filename:"author:Clarke" author:Lem'
    assert expand_entity_terms(query, index) == query
    assert not mentions_entities('tags:x filename:"person:x"')
    assert mentions_entities("tags:x AND Musician:Queen")


def test_entity_and_album_queries():
    catalog = Catalog(_harvest(), EntityIndex([_clarke()]))
    clarke = catalog.person("c1")
    assert entity_query(clarke.entity, ["Author"], catalog, True) == (
        '((author:"Arthur" AND author:"Clarke") OR tags="People/Clarke")')
    row = next(iter(catalog.albums.values()))
    assert album_query(row) == (
        '(album:"A" AND album:"Kind" AND album:"of" AND album:"Magic") '
        'AND albumartist:"Queen"', None)


def test_names_are_split_into_words_as_baloo_does():
    from bagheerasearch.tools.entity_tools.entity_tools import _name_words
    # Symbols and punctuation separate words; apostrophes and middle dots
    # inside a word, and points between digits, do not.
    assert _name_words("◀:꼬깔이") == ["꼬깔이"]
    assert _name_words("A$AP Ferg") == ["A", "AP", "Ferg"]
    assert _name_words("George R.R. Martin") == ["George", "R", "R", "Martin"]
    assert _name_words("Patrick O'Brian & Kevin O’Donnell") == [
        "Patrick", "O'Brian", "Kevin", "O’Donnell"]
    assert _name_words("David Nel·lo, OutlinePDF-Advance 3.00") == [
        "David", "Nel·lo", "OutlinePDF", "Advance", "3.00"]
    # Accents written as combining marks stay in their word.
    assert _name_words("Frank Scha\u0308tzing") == ["Frank", "Schätzing"]


def test_names_with_double_quotes_are_looked_for():
    harvest = Harvest(
        values={"Artist": {'"Joliet" Jake Blues': [1, 2]},
                "Author": {'Leopoldo Alas "Clarín"': [3],
                           "Leopoldo Alas Clarín": [4]}},
        albums=[AlbumOccurrence(title='BSO "Mareas Vivas"', artist='"Joliet" Jake Blues',
                                artist_role="Artist", files=[1, 2])])
    catalog = Catalog(harvest, EntityIndex())
    rows = {row.entity.name: row for row in catalog.persons.values()}
    # Baloo has no escapes and does not always find them as phrases: each
    # word is looked for.
    joliet = rows['"Joliet" Jake Blues'].entity
    assert entity_query(joliet, ["Artist"], catalog) == (
        '(artist:"Joliet" AND artist:"Jake" AND artist:"Blues")')
    clarin = next(row for name, row in rows.items() if "Clar" in name)
    assert entity_query(clarin.entity, ["Author"], catalog) in (
        'author:"Leopoldo Alas Clarín"',
        '(author:"Leopoldo" AND author:"Alas" AND author:"Clarín")')
    album = next(iter(catalog.albums.values()))
    assert album_query(album) == (
        '(album:"BSO" AND album:"Mareas" AND album:"Vivas") AND '
        '(artist:"Joliet" AND artist:"Jake" AND artist:"Blues")', None)
    # Written without its quotes, the name is looked for by its words too.
    assert expand_entity_terms('artist:"Joliet Jake Blues"', None, catalog) == (
        '(artist:"Joliet Jake Blues" OR '
        '(artist:"Joliet" AND artist:"Jake" AND artist:"Blues"))')
    assert expand_entity_terms("musician:'\"Nobody\" Else'", None).startswith(
        '((artist:"Nobody" AND artist:"Else") OR ')


def test_add_entity_names_for_having():
    index = EntityIndex([_clarke()])
    info = {"author": "Arthur C. Clarke & Gentry Lee", "artist": ["Queen"]}
    add_entity_names(info, index)
    assert "Arthur Clarke" in info["author"]
    assert "Gentry Lee" in info["author"]
    assert "Arthur C. Clarke & Gentry Lee" in info["author"]
    assert set(info["musician"]) == {"Queen"}
    assert set(info["person"]) == set(info["author"]) | {"Queen"}


def test_having_filter_reads_the_properties_of_person():
    predicate, needs = _having_filter('person="Arthur Clarke"')
    assert needs["entities"]
    names = {name for name, _key in needs["properties"]}
    assert {"author", "artist", "conductor"} <= names
    info = {"author": "Arthur C. Clarke"}
    add_entity_names(info, EntityIndex([_clarke()]))
    assert predicate(info)
    assert not predicate({"person": ["Gentry Lee"]})
    assert not _having_filter("width>3")[1]["entities"]
    # A virtual property is not a value: tags=Person is a tag.
    predicate, _needs = _having_filter("tags=Person AND person:Lee")
    assert predicate({"tags": ["Person"], "person": ["Gentry Lee"]})


def test_searcher_reads_the_catalog_only_when_needed():
    calls = []

    def load():
        calls.append(1)
        return Catalog(_harvest(), EntityIndex([_clarke()]))

    searcher = BagheeraSearcher.__new__(BagheeraSearcher)
    searcher.alias_index = None
    searcher.entity_index = EntityIndex([_clarke()])
    searcher.entity_catalog = load
    assert searcher.expand_names("tags:x") == "tags:x"
    assert not calls
    assert 'author:"Clarke"' in searcher.expand_names("author:'Arthur Clarke'")
    searcher.expand_names("author:Lem")
    assert calls == [1]


@pytest.fixture
def info_store(tmp_path):
    store = store_module.get_store(str(tmp_path / "info"))
    yield store
    if store_module._STORES.pop(store.path, None) is not None:
        store.env.close()


def test_load_entity_catalog(info_store, tmp_path):
    info_store.save_entity(_clarke())
    harvest_file = str(tmp_path / "harvest.json")
    _harvest().save(harvest_file)
    # The store open in this process is used.
    index, catalog = load_entity_catalog(info_store.path, harvest_file)
    assert [entity.name for entity in index.entities()] == ["Arthur C. Clarke"]
    assert catalog.find_persons("Arthur Clarke")[0].count() == 3
    # A store nobody has open is read and closed again; a missing one is
    # empty.
    del store_module._STORES[info_store.path]
    info_store.env.close()
    assert len(load_entity_index(info_store.path)) == 1
    assert len(load_entity_index(info_store.path)) == 1
    assert len(load_entity_index(str(tmp_path / "missing"))) == 0
