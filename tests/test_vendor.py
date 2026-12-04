"""Tests for the private folder of bundled libraries."""
import sys

from bagheeraview.vendor import add_vendor_path


def test_missing_folder_is_ignored(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "path", list(sys.path))
    missing = str(tmp_path / "missing")
    assert add_vendor_path(missing) is False
    assert missing not in sys.path


def test_folder_goes_first_once(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "path", list(sys.path))
    vendor = str(tmp_path)
    assert add_vendor_path(vendor) is True
    assert add_vendor_path(vendor) is True
    assert sys.path[0] == vendor
    assert sys.path.count(vendor) == 1


def test_bundled_module_is_importable(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.delitem(sys.modules, "bagheera_vendor_probe", raising=False)
    (tmp_path / "bagheera_vendor_probe.py").write_text("BUNDLED = True\n")
    add_vendor_path(str(tmp_path))
    import bagheera_vendor_probe
    assert bagheera_vendor_probe.BUNDLED
