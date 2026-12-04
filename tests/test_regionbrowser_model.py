"""Region browser model: rows, grouping, ordering and incremental updates."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from bagheeraview.core import regionbrowser, regionutils
from bagheeraview.core.constants import ITEM_TYPE_ROLE, PATH_ROLE
from bagheeraview.core.regionbrowser import (
    RegionListModel, apply_region_removal, apply_region_rename)
from bagheeraview.core.regionutils import (
    FileRegions, RegionSelection, regions_from_dicts)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def roots(monkeypatch):
    monkeypatch.setattr(
        regionutils, "get_region_roots",
        lambda key, config=None: {"person_tags": ["Person"],
                                  "pet_tags": ["Pets"]}.get(key, []))


def region(name, x, type_="Face"):
    return {"name": name, "type": type_, "x": x, "y": 0.5, "w": 0.1, "h": 0.1}


class Library:
    """Files of the current set with their tags and regions."""

    def __init__(self):
        self.items = {}
        self.regions = {}
        self.key_calls = 0

    def add(self, path, tags, regions, mtime=1.0):
        self.items[path] = (mtime, list(tags), 0)
        self.regions[path] = FileRegions(path, 1, len(self.regions) + 1, 0.0,
                                         regions_from_dicts(regions))

    def key(self, file_regions, item_region):
        self.key_calls += 1
        return f"{file_regions.file_key}-{item_region.geom}-m0"


def make_model(library):
    model = RegionListModel(library.regions.get, library.key)
    model.set_item_provider(library.items.get)
    model.set_scope(list(library.items))
    return model


def rows(model):
    result = []
    for position in range(model.rowCount()):
        index = model.index(position, 0)
        if model.data(index, ITEM_TYPE_ROLE) == "header":
            result.append(("H", model.data(index, Qt.DisplayRole)))
        else:
            result.append((model.data(index, PATH_ROLE).rsplit("/", 1)[-1],
                           model.data(index, Qt.DisplayRole)))
    return result


@pytest.fixture
def library():
    lib = Library()
    lib.add("/p/b.jpg", ["Person/Ann", "Person/Family/Joe"],
            [region("Joe", 0.2), region("Ann", 0.5), region("", 0.8)])
    lib.add("/p/a.jpg", ["Person/Family/Joe", "Pets/Rex"],
            [region("Joe", 0.3), region("Rex", 0.6, "Pet")])
    return lib


def test_tag_selection_lists_its_regions_sorted_by_name(qapp, library):
    model = make_model(library)
    model.set_selection(RegionSelection("Face", "Person/Family/Joe"))
    assert not model.is_grouped()
    assert rows(model) == [("a.jpg", "Joe"), ("b.jpg", "Joe")]

    model.set_sort_mode("name_desc")
    assert rows(model) == [("b.jpg", "Joe"), ("a.jpg", "Joe")]


def test_type_selection_groups_by_tag_with_unnamed_last(qapp, library):
    model = make_model(library)
    model.set_selection(RegionSelection("Face"))
    assert model.is_grouped()
    assert rows(model) == [
        ("H", "Person/Ann (1)"), ("b.jpg", "Ann"),
        ("H", "Person/Family/Joe (2)"), ("a.jpg", "Joe"), ("b.jpg", "Joe"),
        ("H", "Unnamed (1)"), ("b.jpg", "Unnamed")]
    assert model.region_count() == 4


def test_parent_tag_selection_groups_its_descendants(qapp, library):
    model = make_model(library)
    model.set_selection(RegionSelection("Face", "Person"))
    assert model.is_grouped()
    assert [row for row in rows(model) if row[0] == "H"] == [
        ("H", "Person/Ann (1)"), ("H", "Person/Family/Joe (2)")]


def test_unnamed_selection(qapp, library):
    model = make_model(library)
    model.set_selection(RegionSelection("Face", unnamed=True))
    assert rows(model) == [("b.jpg", "Unnamed")]


def test_rename_updates_one_row_in_place_and_keeps_its_thumbnail_key(
        qapp, library):
    model = make_model(library)
    model.set_selection(RegionSelection("Face", "Person"))
    position = next(p for p in range(model.rowCount())
                    if model.row_at(p).path == "/p/b.jpg"
                    and model.row_at(p).region.name == "Ann")
    old_key = model.row_at(position).key
    resets, changes = [], []
    model.modelReset.connect(lambda: resets.append(True))
    model.dataChanged.connect(lambda first, last, *_: changes.append(first.row()))

    # "Ann" renamed to "Anna" (XMP short name and file tag change).
    library.items["/p/b.jpg"] = (1.0, ["Person/Anna", "Person/Family/Joe"], 0)
    library.regions["/p/b.jpg"] = FileRegions(
        "/p/b.jpg", 1, 1, 0.0, regions_from_dicts(
            [region("Joe", 0.2), region("Anna", 0.5), region("", 0.8)]))
    model.reconcile(["/p/b.jpg"])

    assert not resets
    assert ("H", "Person/Anna (1)") in rows(model)
    assert ("H", "Person/Ann (1)") not in rows(model)
    renamed = next(model.row_at(p) for p in range(model.rowCount())
                   if model.row_at(p).kind == "region"
                   and model.row_at(p).tag == "Person/Anna")
    assert renamed.key == old_key  # Same thumbnail: nothing regenerated.


def test_rename_in_a_flat_view_changes_the_row_without_moving_it(qapp, library):
    model = make_model(library)
    model.set_selection(RegionSelection("Pet", "Pets/Rex"))
    inserted, removed, changed = [], [], []
    model.rowsInserted.connect(lambda *args: inserted.append(args))
    model.rowsRemoved.connect(lambda *args: removed.append(args))
    model.dataChanged.connect(lambda first, *_: changed.append(first.row()))
    library.items["/p/a.jpg"] = (1.0, ["Person/Family/Joe", "Pets/Rex"], 4)
    model.reconcile(["/p/a.jpg"])
    assert not inserted and not removed
    assert changed == [0]


def test_regions_leaving_and_entering_the_selection(qapp, library):
    model = make_model(library)
    model.set_selection(RegionSelection("Face", "Person/Family/Joe"))
    resets = []
    model.modelReset.connect(lambda: resets.append(True))

    # Joe in b.jpg is renamed to Ann: it leaves the selection.
    library.regions["/p/b.jpg"] = FileRegions(
        "/p/b.jpg", 1, 1, 0.0, regions_from_dicts(
            [region("Ann", 0.2), region("Ann", 0.5), region("", 0.8)]))
    model.reconcile(["/p/b.jpg"])
    assert rows(model) == [("a.jpg", "Joe")]

    # A new file with Joe enters the scope.
    library.add("/p/c.jpg", ["Person/Family/Joe"], [region("Joe", 0.4)])
    model.set_scope(list(library.items))
    assert rows(model) == [("a.jpg", "Joe"), ("c.jpg", "Joe")]

    # A file leaves the scope (filtered out).
    model.set_scope(["/p/b.jpg", "/p/c.jpg"])
    assert rows(model) == [("c.jpg", "Joe")]
    assert not resets


def test_last_region_of_a_group_removes_its_header(qapp, library):
    model = make_model(library)
    model.set_selection(RegionSelection("Face"))
    library.regions["/p/b.jpg"] = FileRegions(
        "/p/b.jpg", 1, 1, 0.0, regions_from_dicts([region("Joe", 0.2)]))
    model.reconcile(["/p/b.jpg"])
    assert rows(model) == [
        ("H", "Person/Family/Joe (2)"), ("a.jpg", "Joe"), ("b.jpg", "Joe")]


def test_a_descendant_appearing_in_a_flat_view_regroups(qapp, library):
    model = make_model(library)
    model.set_selection(RegionSelection("Face", "Person/Ann"))
    assert not model.is_grouped()
    library.items["/p/a.jpg"] = (1.0, ["Person/Ann/Junior"], 0)
    library.regions["/p/a.jpg"] = FileRegions(
        "/p/a.jpg", 1, 2, 0.0, regions_from_dicts([region("Junior", 0.3)]))
    model.reconcile(["/p/a.jpg"])
    assert model.is_grouped()
    assert ("H", "Person/Ann/Junior (1)") in rows(model)


def test_headers_are_not_selectable(qapp, library):
    model = make_model(library)
    model.set_selection(RegionSelection("Face"))
    assert not model.flags(model.index(0, 0)) & Qt.ItemIsSelectable
    assert model.flags(model.index(1, 0)) & Qt.ItemIsSelectable


def test_region_row_ids_and_navigation_rows(qapp, library):
    model = make_model(library)
    model.set_selection(RegionSelection("Face"))
    region_rows = model.region_rows()
    assert len(region_rows) == 4
    assert model.row_of_rid(region_rows[2].rid) == \
        next(p for p in range(model.rowCount())
             if model.row_at(p) is region_rows[2])
    assert model.row_of_rid("missing") == -1


@pytest.fixture
def stored_file(monkeypatch, tmp_path):
    """A file whose XMP regions and tags live in memory."""
    state = {
        "regions": [region("Joe", 0.2), region("Joe", 0.6), region("Ann", 0.8)],
        "tags": ["Person/Ann", "Person/Joe", "Place/Home"],
    }

    monkeypatch.setattr(
        regionbrowser.XmpManager, "load_regions",
        staticmethod(lambda path, strict=False:
                     [dict(r) for r in state["regions"]]))
    monkeypatch.setattr(
        regionbrowser.XmpManager, "save_regions",
        staticmethod(lambda path, regions: state.update(
            regions=[dict(r) for r in regions]) or True))
    monkeypatch.setattr(
        regionbrowser, "load_common_metadata",
        lambda path: type("Result", (), {"tags": list(state["tags"])})())

    def set_attribute(path, name, value):
        state["tags"] = sorted(value.split(",")) if value else []

    monkeypatch.setattr(regionbrowser.XattrManager, "set_attribute",
                        staticmethod(set_attribute))
    return state


def test_apply_region_rename_keeps_shared_tags(stored_file):
    first_joe = regions_from_dicts(stored_file["regions"])[0]
    tags = apply_region_rename("/p/x.jpg", first_joe, "Person/Joe",
                               "Person/Family/Joseph")
    assert [r["name"] for r in stored_file["regions"]] == ["Joseph", "Joe", "Ann"]
    # Another region still resolves to Person/Joe: the tag stays.
    assert tags == ["Person/Ann", "Person/Family/Joseph", "Person/Joe",
                    "Place/Home"]
    assert stored_file["tags"] == tags


def test_apply_region_rename_drops_unused_tag(stored_file):
    ann = regions_from_dicts(stored_file["regions"])[2]
    tags = apply_region_rename("/p/x.jpg", ann, "Person/Ann", "Person/Anna")
    assert tags == ["Person/Anna", "Person/Joe", "Place/Home"]


def test_apply_region_rename_of_a_vanished_region(stored_file):
    gone = regions_from_dicts([region("Zoe", 0.4)])[0]
    with pytest.raises(LookupError):
        apply_region_rename("/p/x.jpg", gone, None, "Person/Zoe")


def test_apply_region_removal_updates_tags_like_the_viewer(stored_file):
    regions = regions_from_dicts(stored_file["regions"])
    # One of two Joe regions: the tag is still used.
    assert apply_region_removal("/p/x.jpg", regions[0], "Person/Joe") is None
    assert [r["name"] for r in stored_file["regions"]] == ["Joe", "Ann"]
    # The only Ann region: its tag goes away.
    assert apply_region_removal("/p/x.jpg", regions[2], "Person/Ann") == \
        ["Person/Joe", "Place/Home"]
    assert stored_file["tags"] == ["Person/Joe", "Place/Home"]


def test_extend_scope_adds_only_the_new_rows(qapp, library):
    model = RegionListModel(library.regions.get, library.key)
    model.set_item_provider(library.items.get)
    model.set_scope(["/p/a.jpg"])
    model.set_selection(RegionSelection("Face", "Person/Family/Joe"))
    resets = []
    model.modelReset.connect(lambda: resets.append(True))
    model.extend_scope(["/p/a.jpg", "/p/b.jpg", "/p/missing.jpg"])
    assert rows(model) == [("a.jpg", "Joe"), ("b.jpg", "Joe")]
    assert model.scope() == ["/p/a.jpg", "/p/b.jpg", "/p/missing.jpg"]
    assert not resets


def _big_library(count):
    lib = Library()
    names = ["Ann", "Joe", "Eve", ""]
    for i in range(count):
        name = names[i % len(names)]
        tags = [f"Person/{name}"] if name else []
        lib.add(f"/lib/{i:05d}.jpg", tags,
                [region(name, 0.2), region("Joe", 0.6)], mtime=float(i % 7))
    return lib


def _model_state(model):
    return (rows(model), model.is_grouped(),
            {path: sorted(row.rid for row in found)
             for path, found in model._by_path.items()},
            {key: sorted(row.rid for row in found)
             for key, found in model._by_key.items()},
            dict(model._group_counts))


@pytest.mark.parametrize("selection", [
    RegionSelection("Face"), RegionSelection("Face", "Person/Joe")])
@pytest.mark.parametrize("sort_mode", ["name_asc", "date_desc"])
def test_many_files_are_merged_like_a_rebuild(qapp, selection, sort_mode):
    """Batches above _RECONCILE_LIMIT are merged, not rebuilt from scratch."""
    lib = _big_library(1000)
    paths = list(lib.items)
    model = RegionListModel(lib.regions.get, lib.key)
    model.set_item_provider(lib.items.get)
    model.set_sort_mode(sort_mode)
    model.set_scope(paths[:100])
    model.set_selection(selection)
    matched = []
    original = model._resolved_for
    model._resolved_for = lambda path: matched.append(path) or original(path)
    for start in range(100, 1000, 450):  # Two batches of 450 files.
        model.extend_scope(paths[start:start + 450])
    # Only the files of each batch were matched (not the whole scope).
    assert len(matched) == 900

    expected = RegionListModel(lib.regions.get, lib.key)
    expected.set_item_provider(lib.items.get)
    expected.set_sort_mode(sort_mode)
    expected.set_scope(paths)
    expected.set_selection(selection)
    assert _model_state(model) == _model_state(expected)

    # Leaving the scope in bulk removes their rows and empty groups.
    model.set_scope(paths[:50])
    expected.set_scope(paths[:50])
    expected.rebuild()
    assert _model_state(model) == _model_state(expected)


def test_selection_changes_reuse_the_resolved_tags(qapp, library, monkeypatch):
    """Each click in the tag tree used to resolve every region again."""
    calls = []
    original = regionutils.resolve_region_tag

    def counting(*args, **kwargs):
        calls.append(args[0])
        return original(*args, **kwargs)
    monkeypatch.setattr(regionutils, "resolve_region_tag", counting)
    model = make_model(library)
    model.set_selection(RegionSelection("Face", "Person/Family/Joe"))
    resolved = len(calls)
    assert resolved == 5  # Every region once.
    model.set_selection(RegionSelection("Face", "Person/Ann"))
    model.set_selection(RegionSelection("Pet"))
    assert len(calls) == resolved
    assert rows(model) == [("H", "Pets/Rex (1)"), ("a.jpg", "Rex")]
    # New tags of a file resolve its regions again.
    library.items["/p/a.jpg"] = (1.0, ["Person/Family/Joe", "Pets/Max"], 0)
    model.reconcile(["/p/a.jpg"])
    assert len(calls) == resolved + 2


def test_resolved_tags_cache_follows_the_root_settings(qapp, monkeypatch):
    """A tag rename can change the roots without clearing the cache."""
    from bagheeraview.core import constants

    monkeypatch.setattr(regionutils, "get_region_roots",
                        constants.get_region_roots)
    config = {"person_tags": "Person"}
    file_regions = FileRegions("/p/a.jpg", 1, 1, 0.0,
                               regions_from_dicts([region("Joe", 0.2)]))
    tags = ["Friends/Joe", "Person/Joe"]
    cache = {}
    assert regionutils.resolved_region_tags(
        "/p/a.jpg", file_regions, tags, cache, config) == (
            ("Face", "Person/Joe"),)
    config["person_tags"] = "Friends"
    assert regionutils.resolved_region_tags(
        "/p/a.jpg", file_regions, tags, cache, config) == (
            ("Face", "Friends/Joe"),)


@pytest.mark.parametrize("sort_mode", ["name_asc", "date_desc"])
def test_many_changed_files_move_between_groups_like_a_rebuild(qapp,
                                                               sort_mode):
    """Files of a bulk update can change group, leave one or open one."""
    lib = _big_library(1000)
    paths = list(lib.items)
    model = RegionListModel(lib.regions.get, lib.key)
    model.set_item_provider(lib.items.get)
    model.set_sort_mode(sort_mode)
    model.set_scope(paths)
    model.set_selection(RegionSelection("Face"))
    assert model.is_grouped()
    changed = paths[::2]
    for path in changed:
        mtime, tags, rating = lib.items[path]
        # Each region now resolves to a tag of a new group.
        lib.items[path] = (mtime, [f"Person/New/{tag.rsplit('/', 1)[-1]}"
                                   for tag in tags], rating)
    model.reconcile(changed)

    expected = RegionListModel(lib.regions.get, lib.key)
    expected.set_item_provider(lib.items.get)
    expected.set_sort_mode(sort_mode)
    expected.set_scope(paths)
    expected.set_selection(RegionSelection("Face"))
    assert _model_state(model) == _model_state(expected)


def _counting_resolves(model):
    resolved = []
    original = model._resolved_for
    model._resolved_for = lambda path: resolved.append(path) or original(path)
    return resolved


def test_tag_clicks_only_match_the_files_of_their_node(qapp):
    """A click in the tag tree used to match every file of the scope."""
    lib = _big_library(400)
    model = make_model(lib)
    model.set_selection(RegionSelection("Face", "Person/Ann"))
    resolved = _counting_resolves(model)
    model.set_selection(RegionSelection("Face", "Person/Eve"))
    assert len(resolved) == 100  # Only the files with an Eve region.
    assert {row.path for row in model.region_rows()} == set(resolved)
    resolved.clear()
    model.set_selection(RegionSelection("Face", unnamed=True))
    # The Joe regions of the files not tagged Joe have no tag either.
    assert len(resolved) == 300
    assert {row.path for row in model.region_rows()} == set(resolved)


@pytest.mark.parametrize("selection", [
    RegionSelection("Face"), RegionSelection("Face", "Person"),
    RegionSelection("Face", "Person/Joe"),
    RegionSelection("Face", unnamed=True), RegionSelection("Pet")])
def test_the_tag_index_follows_changes_like_a_rebuild(qapp, library,
                                                      selection):
    """Tags, scope and selection changes keep the index right."""
    model = make_model(library)
    model.set_selection(RegionSelection("Face", "Person/Ann"))

    def check():
        model.set_selection(selection)
        expected = make_model(library)
        expected.set_scope(model.scope())
        expected.set_selection(selection)
        assert rows(model) == rows(expected)

    check()
    # New tags, with the regions shown or not.
    library.items["/p/a.jpg"] = (1.0, ["Person/Joe", "Pets/Rex"], 0)
    model.reconcile(["/p/a.jpg"])
    check()
    library.items["/p/b.jpg"] = (1.0, ["Person/Ann"], 0)
    model.update_index(["/p/b.jpg"])
    check()
    # Files leaving and entering the scope without updating the rows.
    model.set_scope(["/p/b.jpg"], update=False)
    check()
    library.add("/p/c.jpg", ["Person/Joe"], [region("", 0.5, "Pet"),
                                             region("Joe", 0.1)])
    model.extend_scope(["/p/a.jpg", "/p/c.jpg"])
    check()
    # Changes that were not followed are seen after invalidate_index.
    library.items["/p/c.jpg"] = (1.0, [], 0)
    model.invalidate_index()
    check()


def test_the_tag_index_is_built_again_when_the_roots_change(
        qapp, library, monkeypatch):
    from bagheeraview.core.constants import APP_CONFIG

    model = make_model(library)
    model.set_selection(RegionSelection("Face", "Person/Ann"))
    assert model._node_index is not None
    monkeypatch.setitem(APP_CONFIG, "person_tags", "Friends")
    model.update_index(["/p/a.jpg"])  # Not followed: the roots changed.
    assert model._node_index is None
    model.rebuild()
    assert model._node_index is not None
