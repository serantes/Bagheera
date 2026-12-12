"""Changing files while Baloo is not running."""
import logging

from bagheeraview.core import metadatamanager


def test_an_unavailable_baloo_is_warned_about_once(monkeypatch, caplog, capsys):
    available = [False]
    monkeypatch.setattr(metadatamanager, "_baloo_available_cached",
                        lambda: available[0])
    monkeypatch.setattr(metadatamanager, "_baloo_warned", [False])
    caplog.set_level(logging.WARNING, logger=metadatamanager.logger.name)

    def warnings():
        return [record for record in caplog.records
                if "Baloo" in record.getMessage()]

    for _file in range(3):
        metadatamanager.warn_without_baloo()
    assert len(warnings()) == 1
    assert capsys.readouterr().err == ""

    available[0] = True
    metadatamanager.warn_without_baloo()
    assert len(warnings()) == 1

    # Gone again: warned about again.
    available[0] = False
    metadatamanager.warn_without_baloo()
    metadatamanager.warn_without_baloo()
    assert len(warnings()) == 2
