"""Every program identifies its requests to web services in the same way."""
import io
import threading
import urllib.request
from email.message import Message

from bagheerainfo import USER_AGENT, __version__
from bagheerainfo.core import wikidata
from bagheerainfo.gui import wikipedia_summary
from bagheeraview.core import geolocation, modeldownload


def test_the_name_is_the_one_of_the_suite_and_its_version():
    assert USER_AGENT.startswith(f"Bagheera/{__version__} (https://")
    assert "@" not in USER_AGENT


def test_the_clients_share_the_name():
    assert wikidata.USER_AGENT == USER_AGENT
    assert wikipedia_summary.USER_AGENT == USER_AGENT
    geocoder = geolocation._nominatim_geocode.func.__self__
    assert geocoder.headers["User-Agent"] == USER_AGENT


def test_the_download_of_models_is_identified(monkeypatch):
    sent = []

    class Response(io.BytesIO):
        headers = Message()

    def urlopen(request, timeout):
        sent.append(request)
        return Response()

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    modeldownload._read_model_response(
        "https://example.com/model", lambda: False, lambda _chunk: None,
        threading.Event())
    assert sent[0].get_header("User-agent") == USER_AGENT
