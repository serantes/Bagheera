"""The search for the files of a tag in the tag rename dialog."""
from types import SimpleNamespace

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

    monkeypatch.setattr(widgets, "BagheeraSearcher", Searcher)
    dialog = SimpleNamespace(
        tag_path='People/O\'Brien/Say "Hi" - x', all_files=True,
        tag_edit_widget=None, lbl_count=_Label(), progress_bar=_Progress(),
        _may_have_tag=lambda _file_id: True)
    widgets.TagRenameDialog.load_matching_files(dialog)

    assert queries == [
        'tags="People" tags="O\'Brien" tags="Say" tags=\'"Hi"\' tags="x"']
    assert dialog.found_files == [str(photo)]
