#!/usr/bin/env python3
"""
Reverse Image Search Library and CLI.

This module provides a reusable API for:

1. Converting any image to an in-memory JPEG whose largest dimension
   does not exceed 1024 px.
2. Sending that JPEG straight to each search engine, without any
   intermediate image host.
3. Returning the URL of each engine's result page.
4. Optionally opening those pages in the default browser.

How the image reaches each engine:

- Bing, TinEye and Yandex: the image is uploaded from Python to the
  engine's own upload endpoint, and the result page URL is taken from
  the response (a redirect, a query hash or a CBIR id).
- Google Lens: Google answers anonymous uploads with its cookie
  consent page, so the upload has to come from the user's browser. A
  small local HTML page that embeds the image and submits it to Lens
  is written to the cache directory, and its file:// URL is returned.

These upload endpoints are the ones the engines' own web pages use.
They are not documented and may change without notice.

The module can be:

- Imported as a library.
- Executed directly as a command-line tool.

Example (library):

    from reverse_image_search import reverse_image_search

    reverse_image_search(
        "/path/to/image.png",
        engines=["yandex", "bing"],
    )

Example (CLI):

    python reverse_image_search.py image.jpg

    python reverse_image_search.py image.jpg -e yandex bing

PEP 8 and Flake8 compliant.
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import os
import re
import sys
import tempfile
import time
import urllib.parse
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
from PIL import Image


MAX_IMAGE_DIMENSION = 1024
JPEG_QUALITY = 90
REQUEST_TIMEOUT = 30

# Local Lens pages only need to live until the browser has loaded them.
LOCAL_PAGE_MAX_AGE = 3600

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) "
    "Gecko/20100101 Firefox/140.0"
)


def validate_image_path(image_path: str) -> None:
    """
    Validate that the provided path exists and points to a file.

    Args:
        image_path: Path to image.

    Raises:
        FileNotFoundError: If the path does not exist.
        IsADirectoryError: If the path does not point to a file.
    """
    if not os.path.exists(image_path):
        raise FileNotFoundError(f"Path '{image_path}' does not exist.")

    if not os.path.isfile(image_path):
        raise IsADirectoryError(f"Path '{image_path}' is not a file.")


def prepare_image(image_path: str) -> bytes:
    """
    Encode the image as a JPEG suitable for upload.

    The image is converted to RGB and resized so that its largest
    dimension does not exceed MAX_IMAGE_DIMENSION. Aspect ratio is
    preserved.

    Args:
        image_path: Original image path.

    Returns:
        The JPEG bytes.
    """
    with Image.open(image_path) as image:
        image = image.convert("RGB")

        width, height = image.size
        largest_side = max(width, height)

        if largest_side > MAX_IMAGE_DIMENSION:
            scale = MAX_IMAGE_DIMENSION / largest_side
            new_size = (
                max(1, int(width * scale)),
                max(1, int(height * scale)),
            )
            image = image.resize(new_size, Image.Resampling.LANCZOS)

        buffer = io.BytesIO()
        image.save(
            buffer,
            format="JPEG",
            quality=JPEG_QUALITY,
            optimize=True,
        )

    return buffer.getvalue()


def _new_session() -> requests.Session:
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    return session


def _search_bing(jpeg: bytes, session: requests.Session) -> str:
    """Upload to Bing Visual Search and return its result page URL."""
    response = session.post(
        "https://www.bing.com/images/search",
        params={
            "view": "detailv2",
            "iss": "sbiupload",
            "FORM": "SBIIDP",
        },
        files={"imageBin": (None, base64.b64encode(jpeg).decode("ascii"))},
        allow_redirects=False,
        timeout=REQUEST_TIMEOUT,
    )
    response.raise_for_status()

    location = response.headers.get("Location", "")
    if not response.is_redirect or "insightsToken=" not in location:
        raise RuntimeError("Bing did not return a result page.")

    return urllib.parse.urljoin(response.url, location)


def _search_tineye(jpeg: bytes, session: requests.Session) -> str:
    """Upload to TinEye and return its result page URL."""
    response = session.post(
        "https://tineye.com/api/v1/result_json/",
        params={"sort": "score", "order": "desc"},
        files={"image": ("image.jpg", jpeg, "image/jpeg")},
        headers={"Accept": "application/json"},
        timeout=REQUEST_TIMEOUT,
    )
    response.raise_for_status()

    query_hash = str(response.json().get("query_hash", ""))
    if not re.fullmatch(r"[0-9a-f]+", query_hash):
        raise RuntimeError("TinEye did not return a search id.")

    return (
        f"https://tineye.com/search/{query_hash}"
        "?sort=score&order=desc"
    )


def _search_yandex(jpeg: bytes, session: requests.Session) -> str:
    """Upload to Yandex Images and return its result page URL."""
    response = session.post(
        "https://yandex.com/images/touch/search",
        params={
            "rpt": "imageview",
            "format": "json",
            "request": json.dumps(
                {"blocks": [{"block": "cbir-uploader__get-cbir-id"}]},
                separators=(",", ":"),
            ),
        },
        files={"upfile": ("image.jpg", jpeg, "image/jpeg")},
        headers={
            "Accept": "application/json",
            "X-Requested-With": "XMLHttpRequest",
        },
        timeout=REQUEST_TIMEOUT,
    )
    response.raise_for_status()

    try:
        params = response.json()["blocks"][0]["params"]
        cbir_id = params["cbirId"]
        image_url = params["originalImageUrl"]
    except (ValueError, KeyError, IndexError, TypeError) as error:
        raise RuntimeError(
            "Yandex did not return a search id."
        ) from error

    query = urllib.parse.urlencode({
        "cbir_id": cbir_id,
        "rpt": "imageview",
        "url": image_url,
    })
    return f"https://yandex.com/images/search?{query}"


def local_page_dir() -> Path:
    """Directory that holds the local pages that submit images."""
    cache_home = os.environ.get("XDG_CACHE_HOME") or os.path.join(
        os.path.expanduser("~"), ".cache")
    return Path(cache_home) / "bagheeraview" / "reverse-search"


def _remove_stale_pages(directory: Path) -> None:
    cutoff = time.time() - LOCAL_PAGE_MAX_AGE
    for page in directory.glob("*.html"):
        try:
            if page.stat().st_mtime < cutoff:
                page.unlink()
        except OSError:
            pass


_LENS_PAGE = """<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>Google Lens</title>
</head>
<body>
<form id="upload" method="post" enctype="multipart/form-data"
      action="{action}">
<input id="image" type="file" name="encoded_image" accept="image/jpeg">
<noscript><button type="submit">Google Lens</button></noscript>
</form>
<script>
const data = "{data}";
const bytes = Uint8Array.from(atob(data), (c) => c.charCodeAt(0));
const transfer = new DataTransfer();
transfer.items.add(new File([bytes], "image.jpg", {{type: "image/jpeg"}}));
document.getElementById("image").files = transfer.files;
document.getElementById("upload").submit();
</script>
</body>
</html>
"""


def _search_google(jpeg: bytes, session: requests.Session) -> str:
    """
    Write a local page that uploads the image to Google Lens.

    The upload is done by the browser, so Google sees the user's own
    session and consent cookies.
    """
    del session  # The browser performs this upload.

    directory = local_page_dir()
    directory.mkdir(parents=True, exist_ok=True)
    _remove_stale_pages(directory)

    action = "https://lens.google.com/v3/upload?" + urllib.parse.urlencode({
        "ep": "gsbubb",
        "re": "df",
        "st": str(int(time.time() * 1000)),
    })
    page = _LENS_PAGE.format(
        action=action.replace("&", "&amp;"),
        data=base64.b64encode(jpeg).decode("ascii"),
    )

    handle, path = tempfile.mkstemp(
        prefix="lens-", suffix=".html", dir=directory)
    with os.fdopen(handle, "w", encoding="utf-8") as page_file:
        page_file.write(page)

    return Path(path).as_uri()


SEARCH_ENGINES = {
    "bing": {
        "name": "Bing Visual Search",
        "search": _search_bing,
    },
    "google": {
        "name": "Google Lens",
        "search": _search_google,
    },
    "tineye": {
        "name": "TinEye",
        "search": _search_tineye,
    },
    "yandex": {
        "name": "Yandex Images",
        "search": _search_yandex,
    },
}


def get_search_urls(
    image_path: str,
    engines: list[str] | None = None,
    verbose: bool = False,
) -> tuple[dict[str, str], dict[str, str]]:
    """
    Send the image to each engine and collect the result page URLs.

    Engines are queried in parallel. One engine failing does not stop
    the others.

    Args:
        image_path: Original image.
        engines: Engines to use (all of them by default).
        verbose: Enable verbose output.

    Returns:
        Two dictionaries: engine -> result URL for the engines that
        succeeded, and engine -> error message for those that failed.
        Both keep the order of ``engines``.

    Raises:
        ValueError: If an engine is unsupported.
    """
    validate_image_path(image_path)

    if engines is None:
        engines = list(SEARCH_ENGINES)

    for engine in engines:
        if engine not in SEARCH_ENGINES:
            raise ValueError(f"Unsupported engine: {engine}")

    jpeg = prepare_image(image_path)

    def run(engine: str) -> tuple[str, str | None, str | None]:
        if verbose:
            print(f"Sending image to {SEARCH_ENGINES[engine]['name']}...")
        try:
            with _new_session() as session:
                url = SEARCH_ENGINES[engine]["search"](jpeg, session)
        except Exception as error:  # noqa: BLE001 - reported per engine
            return engine, None, str(error)
        return engine, url, None

    urls: dict[str, str] = {}
    errors: dict[str, str] = {}

    if not engines:
        return urls, errors

    with ThreadPoolExecutor(max_workers=len(engines)) as executor:
        for engine, url, error in executor.map(run, engines):
            if url is not None:
                urls[engine] = url
            else:
                errors[engine] = error

    return urls, errors


def reverse_image_search(
    image_path: str,
    engines: list[str] | None = None,
    verbose: bool = False,
) -> tuple[dict[str, str], dict[str, str]]:
    """
    Open reverse image searches in browser.

    Args:
        image_path: Local image path.
        engines: Search engines.
        verbose: Enable verbose output.

    Returns:
        The result URLs and the errors, as get_search_urls returns them.
    """
    urls, errors = get_search_urls(
        image_path=image_path,
        engines=engines,
        verbose=verbose,
    )

    open_search_urls(urls, verbose=verbose)
    return urls, errors


def open_search_urls(urls: dict[str, str], verbose: bool = False) -> None:
    """Open the given reverse-search result URLs in the browser."""
    first_tab = True

    for engine, url in urls.items():
        if verbose:
            name = SEARCH_ENGINES[engine]["name"]
            print(f"Opening {name}")

        if first_tab:
            webbrowser.open(url)
            first_tab = False
        else:
            webbrowser.open_new_tab(url)


def main() -> None:
    """
    Command-line entry point.
    """
    parser = argparse.ArgumentParser(
        description=(
            "Send an image to several search engines and open "
            "their reverse image search results."
        )
    )

    parser.add_argument(
        "image",
        help="Path to local image",
    )

    parser.add_argument(
        "-e",
        "--engines",
        nargs="+",
        choices=list(SEARCH_ENGINES.keys()),
        default=list(SEARCH_ENGINES.keys()),
        help="Search engines to use",
    )

    parser.add_argument(
        "-n",
        "--no-browser",
        action="store_true",
        help="Print the result URLs instead of opening them",
    )

    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable verbose output",
    )

    args = parser.parse_args()

    try:
        if args.no_browser:
            urls, errors = get_search_urls(
                args.image, engines=args.engines, verbose=args.verbose)
            for engine, url in urls.items():
                print(f"{engine}: {url}")
        else:
            _, errors = reverse_image_search(
                image_path=args.image,
                engines=args.engines,
                verbose=args.verbose,
            )
    except Exception as error:
        print(
            f"Error: {error}",
            file=sys.stderr,
        )
        sys.exit(1)

    for engine, message in errors.items():
        print(
            f"{SEARCH_ENGINES[engine]['name']}: {message}",
            file=sys.stderr,
        )

    if errors and len(errors) == len(args.engines):
        sys.exit(1)


if __name__ == "__main__":
    main()
