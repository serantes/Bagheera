import base64
import io
import os
import re
import urllib.parse
from pathlib import Path
from unittest.mock import Mock

import pytest
from PIL import Image

from bagheeraview.core import reverse_image_search as ris


def _response(status=200, json_data=None, headers=None,
              url="https://example.invalid/"):
    response = Mock()
    response.status_code = status
    response.is_redirect = status in (301, 302, 303, 307, 308)
    response.headers = headers or {}
    response.url = url
    response.json.return_value = json_data
    response.raise_for_status.return_value = None
    return response


@pytest.fixture
def image_path(tmp_path):
    path = tmp_path / "wide.png"
    Image.new("RGBA", (3000, 1500), (10, 20, 30, 255)).save(path)
    return str(path)


@pytest.fixture(autouse=True)
def cache_home(tmp_path, monkeypatch):
    home = tmp_path / "cache"
    monkeypatch.setenv("XDG_CACHE_HOME", str(home))
    return home


def test_prepare_image_returns_bounded_rgb_jpeg(image_path):
    jpeg = ris.prepare_image(image_path)

    with Image.open(io.BytesIO(jpeg)) as image:
        assert image.format == "JPEG"
        assert image.mode == "RGB"
        assert image.size == (1024, 512)


def test_bing_returns_the_upload_redirect():
    session = Mock()
    session.post.return_value = _response(
        302,
        headers={"Location": "/images/search?view=detailV2"
                             "&insightsToken=bcid_abc&iss=SBIUPLOADGET"},
        url="https://www.bing.com/images/search?view=detailv2")

    url = ris._search_bing(b"jpeg-bytes", session)

    assert url == ("https://www.bing.com/images/search?view=detailV2"
                   "&insightsToken=bcid_abc&iss=SBIUPLOADGET")
    kwargs = session.post.call_args.kwargs
    assert kwargs["allow_redirects"] is False
    assert kwargs["files"]["imageBin"] == (
        None, base64.b64encode(b"jpeg-bytes").decode("ascii"))


def test_bing_without_redirect_is_an_error():
    session = Mock()
    session.post.return_value = _response(200)

    with pytest.raises(RuntimeError):
        ris._search_bing(b"jpeg-bytes", session)


def test_tineye_builds_the_result_page_from_the_query_hash():
    session = Mock()
    session.post.return_value = _response(json_data={"query_hash": "ab12cd"})

    url = ris._search_tineye(b"jpeg-bytes", session)

    assert url == "https://tineye.com/search/ab12cd?sort=score&order=desc"
    assert session.post.call_args.kwargs["files"]["image"][1] == b"jpeg-bytes"


@pytest.mark.parametrize("query_hash", ["", None, "../evil", "ab12?x=1"])
def test_tineye_rejects_unexpected_query_hashes(query_hash):
    session = Mock()
    session.post.return_value = _response(json_data={"query_hash": query_hash})

    with pytest.raises(RuntimeError):
        ris._search_tineye(b"jpeg-bytes", session)


def test_yandex_builds_the_result_page_from_the_cbir_id():
    session = Mock()
    session.post.return_value = _response(json_data={"blocks": [{"params": {
        "cbirId": "123/abc",
        "originalImageUrl": "https://avatars.example/123/abc/orig",
    }}]})

    url = ris._search_yandex(b"jpeg-bytes", session)

    parsed = urllib.parse.urlparse(url)
    assert parsed.netloc == "yandex.com"
    assert urllib.parse.parse_qs(parsed.query) == {
        "cbir_id": ["123/abc"],
        "rpt": ["imageview"],
        "url": ["https://avatars.example/123/abc/orig"],
    }
    kwargs = session.post.call_args.kwargs
    assert kwargs["files"]["upfile"][1] == b"jpeg-bytes"


def test_yandex_with_unexpected_json_is_an_error():
    session = Mock()
    session.post.return_value = _response(json_data={"blocks": []})

    with pytest.raises(RuntimeError):
        ris._search_yandex(b"jpeg-bytes", session)


def test_google_writes_a_local_page_that_posts_the_image_to_lens(cache_home):
    session = Mock()

    url = ris._search_google(b"jpeg-bytes", session)

    session.post.assert_not_called()
    assert url.startswith("file://")
    page = Path(urllib.parse.unquote(urllib.parse.urlparse(url).path))
    assert page.parent == cache_home / "bagheeraview" / "reverse-search"
    html = page.read_text(encoding="utf-8")
    assert 'action="https://lens.google.com/v3/upload?' in html
    assert 'name="encoded_image"' in html
    assert base64.b64encode(b"jpeg-bytes").decode("ascii") in html


def test_google_removes_stale_local_pages(cache_home):
    directory = cache_home / "bagheeraview" / "reverse-search"
    directory.mkdir(parents=True)
    stale = directory / "lens-old.html"
    stale.write_text("old")
    fresh = directory / "lens-new.html"
    fresh.write_text("new")
    old_time = ris.time.time() - ris.LOCAL_PAGE_MAX_AGE - 10
    os.utime(stale, (old_time, old_time))

    ris._search_google(b"jpeg-bytes", Mock())

    assert not stale.exists()
    assert fresh.exists()


def test_get_search_urls_reports_failures_per_engine(image_path, monkeypatch):
    def failing(jpeg, session):
        raise RuntimeError("down")

    def working(jpeg, session):
        assert jpeg.startswith(b"\xff\xd8")
        return "https://results.example/"

    monkeypatch.setitem(ris.SEARCH_ENGINES, "bing",
                        {"name": "Bing", "search": failing})
    monkeypatch.setitem(ris.SEARCH_ENGINES, "yandex",
                        {"name": "Yandex", "search": working})

    urls, errors = ris.get_search_urls(image_path, engines=["yandex", "bing"])

    assert urls == {"yandex": "https://results.example/"}
    assert errors == {"bing": "down"}


def test_get_search_urls_rejects_unknown_engines(image_path):
    with pytest.raises(ValueError):
        ris.get_search_urls(image_path, engines=["altavista"])


def test_get_search_urls_validates_the_path(tmp_path):
    with pytest.raises(FileNotFoundError):
        ris.get_search_urls(str(tmp_path / "missing.jpg"))


def test_no_engine_needs_a_third_party_host():
    source = Path(ris.__file__).read_text(encoding="utf-8")
    hosts = set(re.findall(r"https://([a-z0-9.-]+)/", source))
    assert hosts <= {"www.bing.com", "tineye.com", "yandex.com",
                     "lens.google.com"}
