"""The Files tab of the Manager opens its search in the other programs."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtWidgets import QApplication

from bagheeramanager.gui import files


@pytest.mark.parametrize("started", [True, False])
def test_a_search_that_does_not_start_is_told(monkeypatch, started):
    process = Mock()
    process.startDetached.return_value = (started, 1 if started else -1)
    monkeypatch.setattr(files, "QProcess", process)
    # It would be taken for an option as an argument of its own.
    panel = SimpleNamespace(_query="-cat", _folder="", status_label=Mock())
    files.FilesPanel.open_in_bagheera_search(panel)
    assert process.startDetached.call_args.args[1][-1] == "--query=-cat"
    assert panel.status_label.setText.called is not started


@pytest.mark.parametrize("started", [True, False])
def test_the_search_opens_in_the_viewer(monkeypatch, started):
    process = Mock()
    process.startDetached.return_value = (started, 1 if started else -1)
    monkeypatch.setattr(files, "QProcess", process)
    panel = SimpleNamespace(_query='tags="cat"', _folder=None, status_label=Mock())
    files.FilesPanel.open_in_bagheera_view(panel)
    _program, arguments = process.startDetached.call_args.args
    assert arguments[-2:] == ["bagheeraview", 'search:/tags="cat"']
    assert panel.status_label.setText.called is not started


@pytest.mark.parametrize("folder", [None, "/m/My Dir's \"x\""])
@pytest.mark.parametrize("query", [
    'tags="A/B c"', 'author="Ann O\'Brien" OR (tags="x y")',
    'artist="AC\\DC"', 'tags="a\\\\b"', 'tags="end\\"'])
def test_the_viewer_reads_the_same_query(query, folder):
    from bagheeraview.core.imagescanner import ImageScanner
    term = files.bagheera_view_term(query, folder)
    assert term.startswith("search:/")
    text, options, _other = ImageScanner._parse_query(None, term[8:])
    assert text == query
    assert options.get("directory") == folder


def test_the_button_opens_search_and_its_menu_both(monkeypatch):
    app = QApplication.instance() or QApplication([])
    process = Mock()
    process.startDetached.return_value = (True, 1)
    monkeypatch.setattr(files, "QProcess", process)
    panel = files.FilesPanel()
    button = panel.open_search_button
    assert not button.isEnabled()
    panel.set_request('tags="cat"')
    assert button.isEnabled()
    assert button.menu().actions() == [panel.open_search_action,
                                       panel.open_view_action]
    button.click()
    panel.open_view_action.trigger()
    opened = [call.args[1][1] for call in process.startDetached.call_args_list]
    assert opened == ["bagheeragui", "bagheeraview"]
    panel.deleteLater()
    app.processEvents()
