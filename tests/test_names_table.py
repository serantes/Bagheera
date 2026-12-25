"""The names table of Bagheera Search answers as the entities and the harvest
it was made of, and it is not used once they change."""
import gc
import hashlib
import os

import lmdb
import pytest

from bagheerainfo.core import catalog as catalog_module
from bagheerainfo.core import names_table
from bagheerainfo.core.aliases import normalize_name
from bagheerainfo.core.catalog import AlbumOccurrence, Catalog, Harvest
from bagheerainfo.core.entities import Entity, EntityIndex
from bagheerainfo.core.names import name_key, split_credits, variant_keys
from bagheerainfo.core.store import TagInformationStore
from bagheerasearch.tools.alias_tools import AliasIndex, alias_tools
from bagheerasearch.tools.entity_tools import (
    add_entity_names, entity_loaders, entity_tools, expand_entity_terms,
    names_of_tags)

ORCHESTRA = ", ".join(f"Músico número {number}" for number in range(60))
NAMES = ["Arthur C. Clarke", "Arthur Clarke", "Clarke, Arthur C.", "ACC",
         "clarke", "Gentry Lee", "아이유", "IU", "John Williams", "Nobody",
         "Greatest Hits", "Grandes éxitos", "GREATEST HITS", ORCHESTRA, "x\ny"]


def _index():
    return EntityIndex([
        Entity(id="1", name="Arthur C. Clarke", aliases=["ACC"], kind="person",
               imported={"wikidata": ["Arthur Clarke"]}, tags=["People/Clarke"]),
        Entity(id="2", name="아이유", aliases=["IU"], real="Lee Ji-eun"),
        Entity(id="3", name="John Williams", roles=["Composer"]),
        Entity(id="4", name="John Williams", roles=["Artist"], aliases=["J. W."]),
        Entity(id="5", name="Greatest Hits", kind="album", artist="Queen",
               aliases=["Grandes éxitos"]),
        Entity(id="6", name="Greatest Hits", kind="album", folder="/music/x"),
    ], credits={name_key("Clarke and Lee"): (
        "Clarke and Lee", ["Arthur C. Clarke", "Gentry Lee"])},
        alias_index=AliasIndex({"People/Clarke": (["Sir Arthur"], None)}))


def _harvest(**changes):
    return Harvest(values={
        "Author": {"Arthur C. Clarke & Gentry Lee": [1, 2], "Clarke and Lee": [3],
                   "arthur c. clarke": [4]},
        "Artist": {"John Williams": [5], "IU": [6, 7], ORCHESTRA: [8]},
        "Composer": {"John Williams": [9], "AA. VV.": [10]},
    }, albums=[AlbumOccurrence("Greatest Hits", artist="Queen", files=[5])],
        index_mtime=12.5, created=1.0, **changes)


def _answers(index, catalog):
    queries = [f'{prop}{op}"{name}"' for name in NAMES for op in (":", "==")
               for prop in ("person", "musician", "album", "author", "artist", "composer")]
    result = [sorted(expand_entity_terms(query, index, catalog, current)
                     .strip("()").split(" OR "))
              for query in queries for current in (True, False)]
    for role, values in _harvest().values.items():
        for value in values:
            info = {role.lower(): value}
            add_entity_names(info, index)
            result.append({name: sorted(names) for name, names in info.items()})
    result += [sorted(names_of_tags([tag], index)) for tag in (
        "People/Clarke", "People/Clarke/2001", "People", "Clarke", "")]
    return result


@pytest.mark.parametrize("with_harvest", [True, False])
def test_the_table_answers_as_what_it_was_made_of(tmp_path, with_harvest):
    index = _index()
    catalog = Catalog(_harvest(), index) if with_harvest else None
    path = str(tmp_path / "table.mdb")
    names_table.write_table(path, ["state"], index, catalog)
    assert os.listdir(tmp_path) == ["table.mdb"]
    # Only for the user, as the harvest.
    assert os.stat(path).st_mode & 0o777 == 0o600

    names = names_table.open_table(path, ["state"])
    assert (names.catalog is not None) is with_harvest
    if with_harvest:
        assert names.catalog.harvest.index_mtime == 12.5
    assert _answers(names.index, names.catalog) == _answers(index, catalog)
    assert "Sir Arthur" in names_of_tags(["People/Clarke"], names.index)


def test_a_table_is_shared_and_can_be_replaced_while_it_is_open(tmp_path):
    path = str(tmp_path / "table.mdb")
    names_table.write_table(path, 1, _index(), None)
    first, second = (names_table.open_table(path, 1) for _ in range(2))
    names_table.write_table(path, 2, EntityIndex(), None)
    third = names_table.open_table(path, 2)
    assert first.index.stored_for_name("IU") and second.index.stored_for_name("ACC")
    assert third.index.stored_for_name("IU") == []
    # The one it replaced is no longer found, though it is still open.
    assert names_table.open_table(path, 1) is None
    del first, second, third
    gc.collect()
    assert names_table.open_table(path, 2) is not None


@pytest.mark.parametrize("content", [None, b"", b"not a table" * 1000])
def test_a_missing_or_damaged_table_is_not_used(tmp_path, content):
    path = tmp_path / "table.mdb"
    if content is not None:
        path.write_bytes(content)
    assert names_table.open_table(str(path), 1) is None


@pytest.fixture
def stored(tmp_path, monkeypatch):
    """A store and a harvest in a folder, and how many times the harvest was
    read whole."""
    store = TagInformationStore(str(tmp_path / "tags"))
    store.save_entity(Entity(id="2", name="아이유", aliases=["IU"]))
    _harvest().save(str(tmp_path / "harvest.json"))
    monkeypatch.setattr(alias_tools, "DEFAULT_TAG_INFO_PATH", store.path)
    monkeypatch.setattr(alias_tools, "opened_store",
                        lambda path: store if path == store.path else None)
    monkeypatch.setattr(entity_tools, "DEFAULT_HARVEST_PATH",
                        str(tmp_path / "harvest.json"))
    monkeypatch.setattr(entity_tools, "DEFAULT_NAMES_TABLE_PATH",
                        str(tmp_path / "table.mdb"))
    reads = []
    load = catalog_module.Harvest.load.__func__
    monkeypatch.setattr(catalog_module.Harvest, "load", classmethod(
        lambda cls, path: reads.append(path) or load(cls, path)))
    yield store, reads
    store.env.close()


def _search(aliases=AliasIndex()):
    index, catalog = entity_loaders(aliases)
    return expand_entity_terms("person:IU", index(), catalog())


def test_the_names_are_read_whole_only_after_a_change(stored, tmp_path):
    store, reads = stored
    found = _search()
    assert "artist" in found
    assert _search() == found and _search() == found
    assert len(reads) == 1

    # An entity of the store.
    store.save_entity(Entity(id="7", name="Kim", aliases=["IU"], tags=["People/Kim"]))
    assert 'tags="People/Kim"' in _search()
    assert 'tags="People/Kim"' in _search()
    assert len(reads) == 2

    # The names harvest.
    harvest = _harvest()
    harvest.values["Lyricist"] = {"IU": [1]}
    harvest.save(str(tmp_path / "harvest.json"))
    assert "lyricist" in _search()
    assert "lyricist" in _search()
    assert len(reads) == 3

    os.unlink(tmp_path / "harvest.json")
    assert "conductor" in _search()
    assert len(reads) == 4


def test_a_change_while_the_names_are_read_is_seen_later(stored, monkeypatch):
    store, reads = stored
    load = entity_tools.load_harvest_catalog

    def load_and_change(index):
        result = load(index)
        store.save_entity(Entity(id="7", name="Kim", aliases=["IU"],
                                 tags=["People/Kim"]))
        return result
    monkeypatch.setattr(entity_tools, "load_harvest_catalog", load_and_change)
    assert "Kim" not in _search()
    monkeypatch.setattr(entity_tools, "load_harvest_catalog", load)
    assert "Kim" in _search()


def test_only_the_entities_do_not_make_the_table(stored, tmp_path):
    index, _catalog = entity_loaders(AliasIndex())
    assert index().stored_for_name("IU")
    assert not (tmp_path / "table.mdb").exists() and not stored[1]


def test_without_aliases_the_table_is_not_used(stored, tmp_path):
    _search(None)
    assert not (tmp_path / "table.mdb").exists()


@pytest.mark.parametrize("error", [OSError("full"), lmdb.Error("full")])
def test_searching_works_when_the_table_cannot_be_written(
        stored, monkeypatch, error):
    def fail(*_args):
        raise error
    expected = _search()
    os.unlink(entity_tools.DEFAULT_NAMES_TABLE_PATH)
    monkeypatch.setattr(names_table, "write_table", fail)
    assert _search() == expected


def test_a_change_in_the_rules_needs_a_new_version():
    """The table has the names already compared: with other rules it would
    give wrong answers until something else changed."""
    texts = [*NAMES, "Stanisław Lem", "J.R.R. Tolkien", "J. R. R. Tolkien",
             "Walter M. Miller Jr.", "Simon & Garfunkel", "A feat. B; C",
             "カタカナ", "Ｆｕｌｌ", "Straße", "아이유 (IU)", "O'Brian", ""]
    rules = [(normalize_name(text), name_key(text), sorted(variant_keys(text)),
              split_credits(text, "Author"), split_credits(text, "Artist"))
             for text in texts]
    digest = hashlib.sha256(repr(rules).encode()).hexdigest()[:16]
    assert (names_table.TABLE_VERSION, digest) == (3, "bc82ab3fbc02e0dc"), \
        "Raise TABLE_VERSION and write the new pair here"
