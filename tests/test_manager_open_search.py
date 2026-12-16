"""The Manager tells when Bagheera Search cannot be started."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from bagheeramanager.gui import files


@pytest.mark.parametrize("started", [True, False])
def test_a_search_that_does_not_start_is_told(monkeypatch, started):
    process = Mock()
    process.startDetached.return_value = (started, 1 if started else -1)
    monkeypatch.setattr(files, "QProcess", process)
    panel = SimpleNamespace(_query="cat", _folder="", status_label=Mock())
    files.FilesPanel.open_in_bagheera_search(panel)
    assert process.startDetached.call_args.args[1][-2:] == ["--query", "cat"]
    assert panel.status_label.setText.called is not started
