import os
from collections import defaultdict
from types import SimpleNamespace

import pytest

from bagheeraview.core import app as app_module


def _photo(tmp_path, mtime=12.5):
    path = tmp_path / "image.jpg"
    path.write_bytes(b"")
    os.utime(path, (mtime, mtime))
    return str(path)


def _run(worker):
    results = []
    worker.signals.finished.connect(lambda *args: results.append(args))
    worker.run()
    return results


@pytest.mark.parametrize(
    ("coordinates", "expected"),
    [((40.0, -3.0), True), (None, False)],
)
def test_gps_lookup_worker_reports_geolocation(
        monkeypatch, tmp_path, coordinates, expected):
    monkeypatch.setattr(
        app_module.MetadataManager, "read_gps",
        lambda _path: coordinates)
    path = _photo(tmp_path)

    results = _run(app_module.GpsLookupWorker(path, 12.5, 0))

    assert results == [(path, 12.5, 0, expected, True)]


@pytest.mark.parametrize("changed", ["modified", "deleted"])
def test_gps_lookup_worker_reports_a_file_changed_meanwhile(
        monkeypatch, tmp_path, changed):
    monkeypatch.setattr(app_module.MetadataManager, "read_gps",
                        lambda _path: (40.0, -3.0))
    path = _photo(tmp_path, mtime=20.0 if changed == "modified" else 12.5)
    if changed == "deleted":
        os.remove(path)

    results = _run(app_module.GpsLookupWorker(path, 12.5, 0))

    assert results == [(path, 12.5, 0, True, False)]


@pytest.mark.parametrize("current", [True, False])
def test_gps_result_is_used_without_touching_the_file(monkeypatch, current):
    def no_stat(_path):
        raise AssertionError("the GUI thread read the file's mtime")

    monkeypatch.setattr(app_module.os.path, "getmtime", no_stat)
    window = SimpleNamespace(
        _gps_status_pending={("/x/a.jpg", 12.5, 0)},
        _gps_status_versions=defaultdict(int), _gps_status_cache={},
        _path_to_model_index={})

    app_module.MainWindow._on_gps_status_read(
        window, "/x/a.jpg", 12.5, 0, True, current)

    assert window._gps_status_pending == set()
    assert window._gps_status_cache == (
        {"/x/a.jpg": (12.5, True)} if current else {})
