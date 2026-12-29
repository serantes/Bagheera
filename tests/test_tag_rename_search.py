"""The search for the files of a tag in the tag rename dialog."""
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from bagheeraview.core import widgets


class _Label:
    def setText(self, _text):
        pass


class _Progress:
    def setRange(self, *_args):
        pass

    def setValue(self, _value):
        pass


def test_tag_words_are_quoted_and_files_are_listed_once(tmp_path, monkeypatch):
    """'O'Brien' broke the query, and each file was looked up in a list."""
    photo = tmp_path / "a.jpg"
    photo.touch()
    queries = []

    class Searcher:
        def search(self, query, _main, _other):
            queries.append(query)
            return [{"path": str(photo)}, {"path": f" {photo} "},
                    {"path": str(tmp_path / "missing.jpg")}]

    monkeypatch.setattr("bagheerasearch.core.search_lib.BagheeraSearcher", Searcher)
    dialog = SimpleNamespace(
        tag_path='People/O\'Brien/Say "Hi" - x', all_files=True,
        tag_edit_widget=None, lbl_count=_Label(), progress_bar=_Progress(),
        _may_have_tag=lambda _file_id: True)
    widgets.TagRenameDialog.load_matching_files(dialog)

    assert queries == [
        'tags="People" tags="O\'Brien" tags="Say" tags=\'"Hi"\' tags="x"']
    assert dialog.found_files == [str(photo)]


@pytest.fixture
def search(tmp_path, monkeypatch):
    """Open the dialog with the results of a search and the indexed tags."""
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(widgets, "APP_CONFIG", {})
    monkeypatch.setattr(widgets, "TAG_INFO_DB_PATH", str(tmp_path / "db"))
    monkeypatch.setattr(widgets, "get_original_tags", lambda _id: ("Person/Ana",))
    created = []

    def create(results, indexed, all_files=True):
        def find(*_args):
            if isinstance(results, Exception):
                raise results
            return iter(results)

        monkeypatch.setattr("bagheerasearch.core.search_lib.BagheeraSearcher",
                            lambda: SimpleNamespace(search=find))
        monkeypatch.setattr(widgets, "read_available_baloo_tags", lambda: indexed)
        dialog = widgets.TagRenameDialog("Person/Ana", all_files=all_files)
        created.append(dialog)
        return dialog

    yield create
    for dialog in created:
        dialog.deleteLater()


@pytest.mark.parametrize("results, indexed", [
    (OSError("The index is damaged"), ["Person/Ana"]),
    # The search does not tell that it cannot read the index.
    ([], None),
    ([], ["Family", "Person/Ana"]),
    ([], ["Person/Ana/Child"])])
def test_a_tag_whose_files_are_not_known_cannot_be_renamed(
        search, results, indexed):
    """Its aliases and the settings would have a name that no file has."""
    dialog = search(results, indexed)
    assert not dialog.btn_accept.isEnabled()
    assert dialog.lbl_count.text().startswith(
        "The files with this tag could not be searched")


def test_a_search_that_fails_halfway_is_not_enough(search, tmp_path):
    photo = tmp_path / "a.jpg"
    photo.touch()

    def results():
        yield {"path": str(photo), "id": "1"}
        raise OSError("The index is damaged")

    assert not search(results(), ["Person/Ana"]).btn_accept.isEnabled()


@pytest.mark.parametrize("indexed", [[], ["Family", "Person/Ana García"]])
def test_a_tag_that_no_file_has_can_be_renamed(search, indexed):
    """It can have aliases or information."""
    dialog = search([], indexed)
    assert dialog.btn_accept.isEnabled()
    assert dialog.lbl_count.text() == "Number of elements with this tag: 0"


def test_the_indexed_tags_are_not_read_with_results(search, tmp_path, monkeypatch):
    photo = tmp_path / "a.jpg"
    photo.touch()
    monkeypatch.setattr(widgets.TagRenameDialog, "_is_tag_indexed",
                        lambda self: pytest.fail("Not needed"))
    dialog = search([{"path": str(photo), "id": "1"}], [])
    assert dialog.btn_accept.isEnabled()
    assert dialog.found_files == [str(photo)]
    # Nor to rename only the viewed files, which are not searched.
    assert search([], [], all_files=False).btn_accept.isEnabled()
