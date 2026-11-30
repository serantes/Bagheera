"""The Open With menu resolves the MIME type in-process."""
from types import SimpleNamespace

from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QMenu

from bagheeraview.core import app


def test_open_with_uses_qmimedatabase(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    path = tmp_path / "photo.png"
    assert QImage(4, 4, QImage.Format_RGB32).save(str(path))
    commands = []

    def check_output(cmd, **_kwargs):
        commands.append(cmd)
        return "viewer.desktop\n"

    monkeypatch.setattr(app.subprocess, "check_output", check_output)
    window = SimpleNamespace(
        _open_with_cache={},
        get_app_info=lambda desktop_id: ("Viewer", "", "/apps/viewer.desktop"))
    menu = QMenu()

    app.MainWindow.populate_open_with_submenu(window, menu, str(path))

    assert commands == [["gio", "mime", "image/png"]]
    assert [action.text() for action in menu.actions()] == ["Viewer"]
