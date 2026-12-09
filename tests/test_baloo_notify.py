"""Notifying Baloo of the files the applications change."""
import logging
from types import SimpleNamespace

from bagheeraview.core import metadatamanager


def test_an_unavailable_baloo_is_warned_about_once(monkeypatch, caplog, capsys):
    available = [False]
    sent = []
    monkeypatch.setattr(metadatamanager, "_baloo_available_cached",
                        lambda: available[0])
    monkeypatch.setattr(metadatamanager, "_baloo_warned", [False])
    bus = SimpleNamespace(call=lambda message, _mode: sent.append(
        message.arguments()))
    monkeypatch.setattr(metadatamanager, "QDBusConnection",
                        SimpleNamespace(sessionBus=lambda: bus))
    caplog.set_level(logging.WARNING, logger=metadatamanager.logger.name)

    def warnings():
        return [record for record in caplog.records
                if "Baloo" in record.getMessage()]

    for name in ("a", "b", "c"):
        metadatamanager.notify_baloo(f"/x/{name}.jpg")
    assert len(warnings()) == 1
    assert capsys.readouterr().err == ""

    available[0] = True
    metadatamanager.notify_baloo("/x/d.jpg")
    assert sent == [["/x/d.jpg"]]

    # Gone again: warned about again.
    available[0] = False
    metadatamanager.notify_baloo("/x/e.jpg")
    metadatamanager.notify_baloo("/x/f.jpg")
    assert len(warnings()) == 2
