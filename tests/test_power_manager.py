"""The screen saver stays inhibited while any viewer asked for it."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from bagheeraview.core import utils
from bagheeraview.core.imageviewer import ImageViewer
from bagheeraview.core.utils import PowerManager


@pytest.fixture
def session(monkeypatch):
    """A fake screen saver service whose Inhibit calls can fail."""
    monkeypatch.setattr(PowerManager, "_inhibit_counter", 0)
    monkeypatch.setattr(PowerManager, "_inhibit_cookie", None)
    fake = SimpleNamespace(fail=False, inhibits=0, releases=[])

    def interface(*_args):
        iface = MagicMock()
        iface.isValid.return_value = True

        def call(*_call_args):
            fake.inhibits += 1
            reply = MagicMock()
            if fake.fail:
                reply.type.return_value = utils.QDBusMessage.MessageType.ErrorMessage
            else:
                reply.type.return_value = utils.QDBusMessage.MessageType.ReplyMessage
                reply.arguments.return_value = [42]
            return reply
        iface.call.side_effect = call
        return iface

    def execute(_program, args):
        fake.releases.append(args[-1])
        return 0

    monkeypatch.setattr(utils, "QDBusInterface", interface)
    monkeypatch.setattr(utils.QDBusConnection, "sessionBus", lambda: None)
    monkeypatch.setattr(utils.QProcess, "execute", execute)
    return fake


def test_a_failed_request_does_not_release_another(session):
    session.fail = True
    PowerManager.inhibit()          # Viewer A: the D-Bus call fails.
    session.fail = False
    PowerManager.inhibit()          # Viewer B: retried, inhibited.

    PowerManager.uninhibit()        # A closes: B still needs it.
    assert session.releases == []

    PowerManager.uninhibit()        # B closes.
    assert session.releases == ["uint32:42"]
    assert session.inhibits == 2


def test_one_session_request_for_several_viewers(session):
    PowerManager.inhibit()
    PowerManager.inhibit()
    PowerManager.uninhibit()
    PowerManager.uninhibit()

    assert session.inhibits == 1
    assert session.releases == ["uint32:42"]


def test_a_viewer_releases_its_request_once(session):
    viewer = SimpleNamespace()
    ImageViewer.inhibit_screensaver(viewer)
    PowerManager.inhibit()          # Another viewer.

    ImageViewer.uninhibit_screensaver(viewer)
    ImageViewer.uninhibit_screensaver(viewer)   # A second close event.

    assert session.releases == []
    assert PowerManager._inhibit_counter == 1
