"""The tree of the Manager, its batches of writes and the dialog of tags."""
import pytest
from PySide6.QtCore import QPersistentModelIndex, Qt
from PySide6.QtWidgets import QApplication

from bagheerainfo.core.catalog import Catalog, Harvest
from bagheerainfo.core.entities import Entity, EntityIndex
from bagheerainfo.core.store import TagInformationStore
from bagheeramanager.gui.model import (
    ENTITY_ROLE, NAME_ROLE, SectionFilterProxy, build_model, sections)
from bagheeramanager.gui.pickers import PersonsFromTagsDialog, TagCandidate


@pytest.fixture
def store(tmp_path):
    store = TagInformationStore(str(tmp_path / "info"))
    yield store
    store.env.close()


@pytest.fixture
def proxy():
    QApplication.instance() or QApplication([])
    harvest = Harvest(values={"Author": {
        "Ana": [1], "ana": [2, 3], "Bea": [1, 2, 3, 4], "Cid": [5]}},
        albums=[], tags={}, kinds={})
    catalog = Catalog(harvest, EntityIndex(
        [Entity(id="x", name="Bea", kind="person", aliases=["Zoe", "Abe"])],
        {}, None))
    proxy = SectionFilterProxy()
    proxy.setSourceModel(build_model(catalog, sections()[0], proxy))
    return proxy


def _names(model, parent=None):
    count = model.rowCount(parent) if parent is not None else model.rowCount()
    return [(model.index(row, 0, parent) if parent is not None
             else model.index(row, 0)).data() for row in range(count)]


def test_the_rows_are_sorted_with_their_names(proxy):
    last = proxy.columnCount() - 1
    proxy.sort(last, Qt.DescendingOrder)
    assert [proxy.index(row, last).data() for row in range(3)] == [
        "4", "3", "1"]
    assert _names(proxy)[0].startswith("Bea")
    proxy.sort(0, Qt.AscendingOrder)
    bea = proxy.index(1, 0)
    assert bea.data(ENTITY_ROLE) == "x"
    assert _names(proxy, bea) == ["Abe", "Zoe"]
    assert proxy.parent(proxy.index(1, 0, bea)) == bea


def test_the_indexes_follow_their_rows(proxy):
    proxy.sort(0, Qt.AscendingOrder)
    bea = proxy.index(1, 0)
    kept = [QPersistentModelIndex(bea),
            QPersistentModelIndex(proxy.index(0, 0, bea))]
    proxy.sort(proxy.columnCount() - 1, Qt.DescendingOrder)
    proxy.sort(0, Qt.DescendingOrder)
    assert kept[0].data(ENTITY_ROLE) == "x"
    assert kept[1].data(NAME_ROLE) == "Abe"
    assert (kept[0].row(), kept[1].row()) == (1, 1)


def test_the_filter_reads_every_name(proxy):
    proxy.set_text("zoé")
    assert proxy.rowCount() == 1
    assert proxy.index(0, 0).data(ENTITY_ROLE) == "x"
    proxy.set_text("nobody")
    assert proxy.rowCount() == 0


def test_a_failed_batch_changes_nothing(store):
    kept = store.save_entity(Entity(id="p:a", name="Ana"))
    generation = store.generation()
    index = store.alias_index()
    with pytest.raises(RuntimeError):
        with store.batch():
            store.delete_entity(kept.id)
            store.save_entity(Entity(id="p:b", name="Bea"))
            store.set_aliases("People/Ana", ["Anita"])
            # What was written is already read inside.
            assert [e.name for e in store.entity_records()[0]] == ["Bea"]
            assert store.alias_index().real_name("People/Ana") is None
            assert store.get_aliases("People/Ana") == ["Anita"]
            raise RuntimeError
    assert store.generation() == generation
    assert [e.name for e in store.entity_records()[0]] == ["Ana"]
    assert store.alias_index() is index


def test_a_batch_is_one_change(store):
    with store.batch():
        with store.batch():
            store.save_entity(Entity(id="p:a", name="Ana"))
        store.save_entity(Entity(id="p:b", name="Bea"))
    assert {e.name for e in store.entity_records()[0]} == {"Ana", "Bea"}


def test_the_caches_survive_a_failed_batch(store):
    """The counter of an undone batch may be reached by other writes."""
    with pytest.raises(RuntimeError):
        with store.batch():
            store.save_entity(Entity(id="p:a", name="Ana"))
            store.entity_records()
            raise RuntimeError
    store.save_entity(Entity(id="p:b", name="Bea"))
    assert [e.name for e in store.entity_records()[0]] == ["Bea"]


def test_joining_keeps_the_real_name_and_the_description(store):
    stage = store.save_entity(Entity(id="p:stage", name="Stage Name"))
    real = store.save_entity(Entity(
        id="p:real", name="Real Name", real="Real Name",
        description="Singer"))
    joined = store.merge_entities(stage, [real])
    assert (joined.name, joined.real, joined.description) == (
        "Stage Name", "Real Name", "Singer")
    # Those of the target win.
    other = store.save_entity(Entity(
        id="p:other", name="Other", real="Other", description="Writer"))
    joined = store.merge_entities(joined, [other])
    assert (joined.real, joined.description) == ("Real Name", "Singer")


def test_an_entity_copy_does_not_change_the_original():
    entity = Entity(id="x", name="Ana", aliases=["A"], imported={"w": ["B"]},
                    ids={"w": "1"}, tags=["t"], roles=["Author"])
    copy = entity.copy()
    assert copy == entity
    copy.aliases.append("x")
    copy.imported["w"].append("x")
    copy.ids["x"] = "x"
    copy.tags.append("x")
    copy.roles.append("x")
    assert entity == Entity(
        id="x", name="Ana", aliases=["A"], imported={"w": ["B"]},
        ids={"w": "1"}, tags=["t"], roles=["Author"])


def test_checking_every_tag_updates_the_dialog_once(monkeypatch):
    QApplication.instance() or QApplication([])
    updates = []
    update = PersonsFromTagsDialog._update_ok
    monkeypatch.setattr(PersonsFromTagsDialog, "_update_ok",
                        lambda self, *args: updates.append(1) or update(self))
    dialog = PersonsFromTagsDialog([
        TagCandidate(f"People/{n}", str(n), 1, ()) for n in range(5)])
    updates.clear()
    dialog._check_all(Qt.Unchecked)
    assert (len(updates), dialog.ok_button.isEnabled()) == (1, False)
    dialog._check_all(Qt.Checked)
    assert (len(updates), len(dialog.chosen())) == (2, 5)
    assert dialog.ok_button.isEnabled()


def test_an_imported_name_that_is_also_an_alias_is_shown_once():
    QApplication.instance() or QApplication([])
    catalog = Catalog(Harvest(), EntityIndex([Entity(
        id="x", name="Bea", kind="person", aliases=["Zoe"],
        imported={"wikidata": ["Zoé", "Abe"]})]))
    proxy = SectionFilterProxy()
    proxy.setSourceModel(build_model(catalog, sections()[0], proxy))
    proxy.sort(0, Qt.AscendingOrder)
    assert _names(proxy, proxy.index(0, 0)) == ["Abe", "Zoe"]
