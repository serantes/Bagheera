from types import SimpleNamespace

from bagheeraview.core import app as app_module
from bagheeraview.core.app import MainWindow
from bagheeraview.core import xattrmanager


class FakeSignal:
    def connect(self, callback):
        self.callback = callback


class FakeTimer:
    instances = []

    def __init__(self, _parent):
        self.timeout = FakeSignal()
        self.start_count = 0
        self.deleted = False
        self.__class__.instances.append(self)

    def setSingleShot(self, _single_shot):
        pass

    def setInterval(self, _interval):
        pass

    def start(self):
        self.start_count += 1

    def deleteLater(self):
        self.deleted = True


def test_the_time_of_a_modified_path_restarts_with_each_change(
        monkeypatch, tmp_path):
    FakeTimer.instances = []
    monkeypatch.setattr(app_module, "QTimer", FakeTimer)
    window = SimpleNamespace(
        _paths_being_modified_by_app=set(),
        _app_modified_path_timers={},
    )
    window._expire_app_modified_path = lambda path: (
        MainWindow._expire_app_modified_path(window, path))
    path = str(tmp_path / "first.jpg")
    other_path = str(tmp_path / "second.jpg")

    MainWindow._mark_path_as_app_modified(window, path)
    timer = window._app_modified_path_timers[path]
    MainWindow._mark_path_as_app_modified(window, other_path)
    MainWindow._mark_path_as_app_modified(window, path)

    assert timer.start_count == 2
    # Not their folder, which other programs may move or delete.
    assert window._paths_being_modified_by_app == {path, other_path}

    timer.timeout.callback()

    assert window._paths_being_modified_by_app == {other_path}
    assert set(window._app_modified_path_timers) == {other_path}
    assert timer.deleted


def test_delete_marks_path_again_after_operation_completes(monkeypatch, tmp_path):
    path = str(tmp_path / "image.jpg")
    marked_paths = []
    forgotten_paths = []
    removed_paths = []
    window = SimpleNamespace(
        _mark_path_as_app_modified=marked_paths.append,
        _forget_path=lambda path, _names_left: forgotten_paths.append(path),
    )
    monkeypatch.setattr(
        app_module.os, "remove", lambda target: removed_paths.append(target))

    MainWindow.delete_file_by_path(window, path, permanent=True)

    assert removed_paths == [path]
    assert marked_paths == [path, path]
    assert forgotten_paths == [path]


def test_xattr_write_marks_path_after_metadata_write_and_mtime_restore(
        monkeypatch, tmp_path):
    path = tmp_path / "image.jpg"
    path.touch()
    events = []
    real_utime = app_module.os.utime

    def setxattr(_path, _name, _value):
        events.append("setxattr")

    def restore_mtime(target, **kwargs):
        real_utime(target, **kwargs)
        events.append("restore_mtime")

    monkeypatch.setattr(xattrmanager.os, "setxattr", setxattr)
    monkeypatch.setattr(xattrmanager.os, "utime", restore_mtime)
    monkeypatch.setattr(
        xattrmanager, "mark_app_modified",
        lambda _path: events.append("mark_app_modified"))
    monkeypatch.setattr(
        xattrmanager, "warn_without_baloo",
        lambda: events.append("warn_without_baloo"))

    xattrmanager.XattrManager.set_attribute(str(path), "user.test", "value")

    assert events == [
        "setxattr", "restore_mtime", "mark_app_modified", "warn_without_baloo"
    ]
