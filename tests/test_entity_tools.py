"""Tests for the names of people and albums in Bagheera Search."""
import importlib

import pytest

from bagheerainfo.core.aliases import AliasIndex
from bagheerainfo.core.catalog import AlbumOccurrence, Catalog, Harvest
from bagheerainfo.core.entities import Entity, EntityIndex
from bagheerainfo.core import store as store_module
from bagheerasearch.core.search_lib.search import (
    BagheeraSearcher, _having_filter)
from bagheerasearch.tools.entity_tools import entity_tools
from bagheerasearch.tools.entity_tools import (
    add_entity_names, album_query, entity_loaders, entity_query,
    expand_entity_terms, load_entity_catalog, load_entity_index,
    mentions_entities, names_of_tags)

# The package exports a function called search too.
search_module = importlib.import_module("bagheerasearch.core.search_lib.search")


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
        tags={"People/Clarke": [1, 2, 3, 4, 5, 6, 7]})


def _clarke():
    return Entity(id="c1", name="Arthur C. Clarke", kind="person",
                  aliases=["Arthur Clarke"], tags=["People/Clarke"])


def test_expansion_uses_the_spellings_found_in_each_property():
    catalog = Catalog(_harvest(), EntityIndex([_clarke()]))
    expanded = expand_entity_terms('author:"Arthur Clarke"', None, catalog)
    # "Arthur C. Clarke" is found inside "Arthur C. Clarke & Gentry Lee".
    assert expanded == '(author:"Arthur Clarke" OR author:"Arthur C. Clarke")'
    # A spelling found as written is not repeated; Baloo finds "ł" only as
    # "ł".
    assert expand_entity_terms('author:"Stanislaw Lem"', None, catalog) == (
        '(author:"Stanislaw Lem" OR author:"Stanisław Lem")')
    # A word written is not repeated.
    assert expand_entity_terms('artist:Queen', None, catalog) == 'artist:Queen'


@pytest.mark.parametrize(("query", "expected"), [
    ("author:O'Brien", "author:O'Brien"),
    ("musician:O'Brien", """(artist:"O'Brien" OR composer:"O'Brien")"""),
    # Two loose apostrophes do not hide what is between them.
    ("don't musician:Queen can't", """don't (artist:"Queen" OR composer:"Queen") can't"""),
    ("musician:'Queen'", '(artist:"Queen" OR composer:"Queen")'),
    ("title:'musician:Queen'", "title:'musician:Queen'"),
    # One that is never closed is part of the name.
    ("musician:'Queen", """(artist:"'Queen" OR composer:"'Queen")"""),
])
def test_an_apostrophe_is_part_of_a_name(monkeypatch, query, expected):
    """A name was cut at its apostrophe, and nothing was found."""
    monkeypatch.setitem(entity_tools.ROLE_GROUPS, "musician", ("Artist", "Composer"))
    assert expand_entity_terms(query, None) == expected


def test_person_and_musician_look_in_several_properties():
    catalog = Catalog(_harvest(), EntityIndex([_clarke()]))
    assert expand_entity_terms('musician:"Freddie Mercury"', None, catalog) == (
        '(artist:"Freddie Mercury" OR composer:"Freddie Mercury")')
    assert expand_entity_terms("person:'Arthur Clarke'", None, catalog) == (
        '(author:"Arthur C. Clarke" OR tags="People/Clarke")')
    # Without entities, person looks for the text in every person property.
    expanded = expand_entity_terms("person:Nobody AND type:audio", None)
    assert expanded.startswith('(author:"Nobody" OR artist:"Nobody"')
    assert expanded.endswith(' OR conductor:"Nobody") AND type:audio')


def test_expansion_without_harvest_uses_stored_names():
    index = EntityIndex([_clarke()])
    assert expand_entity_terms("author='Arthur Clarke'", index) == (
        '(author=\'Arthur Clarke\' OR author="Arthur C. Clarke")')
    # Quoted texts are left alone, and unknown names stay as written.
    query = 'filename:"author:Clarke" author:Lem'
    assert expand_entity_terms(query, index) == query
    assert not mentions_entities('tags:x filename:"person:x"')
    assert mentions_entities("tags:x AND Musician:Queen")


def test_entity_and_album_queries():
    catalog = Catalog(_harvest(), EntityIndex([_clarke()]))
    clarke = catalog.person("c1")
    assert entity_query(clarke.entity, ["Author"], catalog, True) == (
        '(author="Arthur C. Clarke" OR tags="People/Clarke")')
    # A name of one word is a whole word: "Queen" is not "Queens".
    queen = next(row for row in catalog.persons.values() if row.entity.name == "Queen")
    assert entity_query(queen.entity, ["Artist"], catalog) == 'artist="Queen"'
    row = next(iter(catalog.albums.values()))
    assert album_query(row) == (
        'album="A Kind of Magic" AND albumartist="Queen"', None)


def test_names_with_double_quotes_are_looked_for():
    harvest = Harvest(
        values={"Artist": {'"Joliet" Jake Blues': [1, 2]},
                "Author": {'Leopoldo Alas "Clarín"': [3],
                           "Leopoldo Alas Clarín": [4]}},
        albums=[AlbumOccurrence(title='BSO "Mareas Vivas"', artist='"Joliet" Jake Blues',
                                artist_role="Artist", files=[1, 2])])
    catalog = Catalog(harvest, EntityIndex())
    rows = {row.entity.name: row for row in catalog.persons.values()}
    # Baloo has no escapes: the double quotes are written as spaces.
    joliet = rows['"Joliet" Jake Blues'].entity
    assert entity_query(joliet, ["Artist"], catalog) == 'artist="Joliet Jake Blues"'
    clarin = next(row for name, row in rows.items() if "Clar" in name)
    assert entity_query(clarin.entity, ["Author"], catalog) == (
        'author="Leopoldo Alas Clarín"')
    album = next(iter(catalog.albums.values()))
    assert album_query(album) == (
        'album="BSO Mareas Vivas" AND artist="Joliet Jake Blues"', None)
    # Written without its quotes, the name finds the same files.
    assert expand_entity_terms('artist:"Joliet Jake Blues"', None, catalog) == (
        'artist:"Joliet Jake Blues"')
    assert expand_entity_terms("musician:'\"Nobody\" Else'", None).startswith(
        '(artist:"Nobody Else" OR ')


def test_add_entity_names_for_having():
    index = EntityIndex([_clarke()])
    info = {"author": "Arthur C. Clarke & Gentry Lee", "artist": ["Queen"]}
    add_entity_names(info, index)
    assert "Arthur Clarke" in info["author"]
    assert "Gentry Lee" in info["author"]
    assert "Arthur C. Clarke & Gentry Lee" in info["author"]
    assert set(info["musician"]) == {"Queen"}
    assert set(info["person"]) == set(info["author"]) | {"Queen"}


def test_the_names_of_a_value_are_looked_for_once(monkeypatch):
    index = EntityIndex([_clarke()])
    author = "Arthur C. Clarke"
    expected = {"author": author, "artist": [author, "Queen"]}
    add_entity_names(expected, index)
    resolve, asked = index.resolve_value, []
    monkeypatch.setattr(index, "resolve_value", lambda value, role:
                        asked.append(value) or resolve(value, role))
    known = {}
    for _ in range(3):
        info = {"author": author, "artist": [author, "Queen"]}
        add_entity_names(info, index, (), known)
        assert info == expected
        # Each file has its own lists.
        info["author"].append("Someone else")
        info["person"].clear()
    assert asked == [author, author, "Queen"] or asked == [author, "Queen", author]


def test_the_names_kept_have_a_limit(monkeypatch):
    monkeypatch.setattr(entity_tools, "_MOST_VALUES", 3)
    known = {}
    for number in range(10):
        info = {"author": f"Author {number}"}
        add_entity_names(info, None, (), known)
        assert info["author"] == [f"Author {number}"]
        assert len(known) <= 3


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


def test_names_of_tags():
    index = EntityIndex([
        _clarke(), Entity(id="c2", name="山田はなこ", tags=["Person/Yamada Hanako"])],
        alias_index=AliasIndex({"People/Clarke": (["Sir Arthur"], None)}))
    # The names of the tag are names of the person, as in a query.
    assert names_of_tags(["People/Clarke"], index) == [
        "Arthur C. Clarke", "Arthur Clarke", "Clarke", "Sir Arthur"]
    # The subtags are of the person too, but not the levels above, the words
    # of a tag nor other tags that start as it.
    assert names_of_tags(["Person/Yamada Hanako/Work"], index) == ["山田はなこ", "Yamada Hanako"]
    assert names_of_tags(
        ["Person", "Yamada Hanako", "Person/Yamada Hanako 2", "People"], index) == []
    assert names_of_tags(
        ["Person/Yamada Hanako", "Person/Yamada Hanako/Work"], index) == ["山田はなこ", "Yamada Hanako"]


@pytest.mark.parametrize(("having", "expected"), [
    ('person="Yamada Hanako"', True), ('person=="山田はなこ"', True), ("person:Yamada", True),
    ('person!="Yamada Hanako"', False), ('NOT person="Yamada Hanako"', False),
    ("person=Queen", True), ('person="Arthur Clarke"', False), ('person=""', False),
    # Only person looks in the tags, as in a query.
    ('musician="Yamada Hanako"', False), ('artist="Yamada Hanako"', False), ('author=""', True),
])
def test_having_finds_a_person_by_the_linked_tags(monkeypatch, having, expected):
    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda self, path: None)
    monkeypatch.setattr(search_module, "get_properties",
                        lambda _file_id, _keys=None: {"artist": "Queen"})
    monkeypatch.setattr(search_module, "get_original_tags",
                        lambda _file_id: ("Person/Yamada Hanako/Work", "Places/Beach"))
    searcher = BagheeraSearcher(entity_index=EntityIndex([
        _clarke(), Entity(id="c2", name="山田はなこ", tags=["Person/Yamada Hanako"])]))
    predicate, needs = _having_filter(having)
    for _ in range(2):  # The second time, with the names already found.
        info = searcher._get_item_info({"path": "/a.jpg"}, 1, needs)
        assert predicate(info) is expected
    # Without the entities (--no-aliases), the tags name nobody.
    searcher.entity_index = None
    info = searcher._get_item_info({"path": "/a.jpg"}, 1, needs)
    assert info.get("person", ["Queen"]) == ["Queen"]


def test_having_finds_a_name_that_only_the_linked_tag_has():
    index = EntityIndex([_clarke()], alias_index=AliasIndex(
        {"People/Clarke": (["Sir Arthur"], None)}))
    # The query finds the files of the author by that name.
    assert "Arthur C. Clarke" in expand_entity_terms('author:"Sir Arthur"', index)
    info = {"author": "Arthur C. Clarke"}
    add_entity_names(info, index)
    assert "Sir Arthur" in info["author"] and "Sir Arthur" in info["person"]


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
    assert "Arthur C. Clarke" in searcher.expand_names("author:'Arthur Clarke'")
    searcher.expand_names("author:Lem")
    assert calls == [1]


@pytest.mark.parametrize(("query", "having", "read"), [
    ("tags:Person type:image", None, False),
    ("", "tags=Person AND width>3", False),
    ("", "NOT tags:musician", False),
    ("", "person:Clarke", True),
    ("", "tags=x AND 'person' != Clarke", True),
    ("", "author:Clarke", True),
    ("person:Clarke", None, True),
])
def test_searcher_reads_the_entities_only_when_needed(
        monkeypatch, query, having, read):
    calls = []
    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper",
                        lambda self, path: None)
    monkeypatch.setattr(BagheeraSearcher, "_execute_query", lambda self, options: [
        {"id": "1", "path": "/a"}, {"id": "2", "path": "/b"}])
    for reader in ("get_properties", "get_xattr_terms", "get_original_tags"):
        monkeypatch.setattr(search_module, reader, lambda *args: {})
    searcher = BagheeraSearcher(
        entity_index=lambda: calls.append(1) or EntityIndex([_clarke()]),
        entity_catalog=lambda: None)
    list(searcher.search(query, {}, {"having": having}))
    assert calls == ([1] if read else [])


def test_entity_loaders_read_once(monkeypatch):
    calls = []
    monkeypatch.setattr(entity_tools, "load_entity_index", lambda alias_index: (
        calls.append("index") or [alias_index]))
    monkeypatch.setattr(entity_tools, "load_harvest_catalog", lambda index: (
        calls.append("catalog") or ("catalog of", index)))
    index, catalog = entity_loaders("aliases")
    assert calls == []
    assert catalog() == ("catalog of", ["aliases"])
    assert catalog() is catalog()
    assert index() is catalog()[1]
    assert calls == ["index", "catalog"]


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


def test_an_old_harvest_does_not_limit_the_properties():
    """A file indexed after the harvest may have a name in a new property."""
    catalog = Catalog(_harvest(), EntityIndex([_clarke()]))

    def expand(query):
        return expand_entity_terms(query, None, catalog, current=False)

    expanded = expand('musician:"Freddie Mercury"')
    assert expanded.startswith('(artist:"Freddie Mercury" OR albumartist:"Freddie Mercury"')
    assert expanded.count("Freddie Mercury") == len(
        entity_tools.ROLE_GROUPS["musician"])
    # The aliases that no file had, and the linked tags.
    expanded = expand('person:"Arthur C. Clarke"')
    assert 'author:"Arthur Clarke"' in expanded
    assert 'composer:"Arthur C. Clarke"' in expanded
    assert expanded.endswith(' OR tags="People/Clarke")')
    # A stored person in a property where the harvest has no file of them.
    assert expand('composer:"Arthur Clarke"') == (
        '(composer:"Arthur Clarke" OR composer:"Arthur C. Clarke")')
    # The spellings found are still looked for.
    assert expand('author:"Stanislaw Lem"') == (
        '(author:"Stanislaw Lem" OR author:"Stanisław Lem")')


def test_an_old_harvest_does_not_replace_the_name_by_a_similar_one():
    harvest = Harvest(values={"Artist": {"Mercury, Freddie": [1]}})
    catalog = Catalog(harvest, EntityIndex())
    current = expand_entity_terms('musician:"Freddie Mercury"', None, catalog)
    assert current == '(artist:"Mercury, Freddie")' or \
        current == 'artist:"Mercury, Freddie"'
    old = expand_entity_terms('musician:"Freddie Mercury"', None, catalog, False)
    assert 'artist:"Mercury, Freddie"' in old
    assert 'composer:"Freddie Mercury"' in old


def test_the_harvest_is_old_when_the_index_changes(monkeypatch):
    from bagheerasearch.tools import harvest_tools
    monkeypatch.setattr(harvest_tools.harvest_tools, "baloo_index_mtime",
                        lambda tools=None: 7.0)
    harvest = _harvest()
    harvest.index_mtime = 7.0
    catalog = Catalog(harvest, EntityIndex([_clarke()]))
    assert entity_tools.catalog_is_current(catalog)
    searcher = BagheeraSearcher.__new__(BagheeraSearcher)
    searcher.alias_index = None
    searcher.entity_index = catalog.index
    searcher.entity_catalog = catalog
    query = "musician:'Freddie Mercury'"
    assert "lyricist" not in searcher.expand_names(query)
    harvest.index_mtime = 6.0
    assert not entity_tools.catalog_is_current(catalog)
    assert "lyricist" in searcher.expand_names(query)
    assert entity_tools.catalog_is_current(None)
