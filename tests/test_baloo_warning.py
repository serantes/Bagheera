"""Changing files while Baloo is not running."""
import logging

from bagheeraview.core import xattrmanager


def test_an_unavailable_baloo_is_warned_about_once(monkeypatch, caplog, capsys):
    available = [False]
    monkeypatch.setattr(xattrmanager, "_baloo_available_cached",
                        lambda: available[0])
    monkeypatch.setattr(xattrmanager, "_baloo_warned", [False])
    caplog.set_level(logging.WARNING, logger=xattrmanager.logger.name)

    def warnings():
        return [record for record in caplog.records
                if "Baloo" in record.getMessage()]

    for _file in range(3):
        xattrmanager.warn_without_baloo()
    assert len(warnings()) == 1
    assert capsys.readouterr().err == ""

    available[0] = True
    xattrmanager.warn_without_baloo()
    assert len(warnings()) == 1

    # Gone again: warned about again.
    available[0] = False
    xattrmanager.warn_without_baloo()
    xattrmanager.warn_without_baloo()
    assert len(warnings()) == 2
