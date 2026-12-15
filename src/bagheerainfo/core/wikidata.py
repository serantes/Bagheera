"""
Wikidata: identify an entity and import its names, kind and identifiers.

Only what the user asks for is sent: the name looked for, or the
identifier of the chosen item. The functions read the public API with
urllib (no extra dependency) and never run in the GUI thread (see
bagheeramanager).

Classes:
    WikidataItem: What an item of Wikidata says about an entity.
    WikidataError: The request failed.

Functions:
    search_items: Look for items by name.
    get_item: Read an item.
    apply_item: Copy an item into an entity.
    entity_links: The links of an entity (Wikipedia, Wikidata, ISFDB...).
"""
import json
import logging
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from .. import __version__
from .entities import ALBUM_KIND
from .names import clean_names

logger = logging.getLogger(__name__)

API_URL = "https://www.wikidata.org/w/api.php"
# A generic client name: no contact details of the user are sent.
USER_AGENT = f"BagheeraManager/{__version__}"
TIMEOUT = 15.0
MAX_BYTES = 4 * 1024 * 1024

#: Kinds of entity by the class of the item (property P31, "instance of").
KIND_BY_CLASS = {
    "Q5": "person",
    "Q215380": "group",       # Musical group.
    "Q2088357": "group",      # Musical ensemble.
    "Q5741069": "group",      # Rock band.
    "Q9212979": "group",      # Musical duo.
    "Q281643": "group",       # Musical trio.
    "Q216337": "group",       # Girl group.
    "Q641066": "group",       # Boy band.
    "Q43229": "organization",
    "Q4830453": "organization",  # Business.
    "Q18127": "organization",    # Record label.
    "Q2085381": "organization",  # Publisher.
    "Q482994": "album",
    "Q208569": "album",          # Studio album.
    "Q209939": "album",          # Live album.
    "Q222910": "album",          # Compilation album.
    "Q169930": "album",          # Extended play.
}

#: Identifiers kept from the claims of an item, by property.
ID_PROPERTIES = {
    "P1233": "isfdb",
    "P434": "musicbrainz",
    "P436": "musicbrainz-release-group",
    "P1953": "discogs",
    "P345": "imdb",
    "P648": "openlibrary",
    "P214": "viaf",
    "P856": "website",
}

#: How each identifier becomes a link: label and URL pattern.
LINK_PATTERNS = {
    "wikidata": ("Wikidata", "https://www.wikidata.org/wiki/{}"),
    "isfdb": ("ISFDB", "https://www.isfdb.org/cgi-bin/ea.cgi?{}"),
    "musicbrainz": ("MusicBrainz", "https://musicbrainz.org/artist/{}"),
    "musicbrainz-release-group": (
        "MusicBrainz", "https://musicbrainz.org/release-group/{}"),
    "discogs": ("Discogs", "https://www.discogs.com/artist/{}"),
    "imdb": ("IMDb", "https://www.imdb.com/name/{}"),
    "openlibrary": ("Open Library", "https://openlibrary.org/authors/{}"),
    "viaf": ("VIAF", "https://viaf.org/viaf/{}"),
    "website": (None, "{}"),
}

_LANGUAGE = re.compile(r"^[a-z]{2,3}(-[a-z0-9]+)*$")
_ITEM_ID = re.compile(r"^Q\d+$")


class WikidataError(Exception):
    """A request to Wikidata failed or returned something unexpected."""


@dataclass
class WikidataItem:
    """What an item of Wikidata says about an entity.

    Attributes:
        id (str): The item ("Q456").
        label (str): Its name in the first language that has one.
        description (str): Its description, likewise.
        names (list[str]): Labels and aliases in the languages asked for.
        kind (str): Kind of entity (see KIND_BY_CLASS); "" when unknown.
        sitelinks (dict[str, str]): Wikipedia articles by language.
        ids (dict[str, str]): Other identifiers (see ID_PROPERTIES).
    """

    id: str
    label: str = ""
    description: str = ""
    names: list = field(default_factory=list)
    kind: str = ""
    sitelinks: dict = field(default_factory=dict)
    ids: dict = field(default_factory=dict)


def _languages(languages):
    result = [code.strip().lower() for code in languages or ("en",)
              if code and _LANGUAGE.match(code.strip().lower())]
    return list(dict.fromkeys(result)) or ["en"]


def fetch_json(params):
    """Return the answer of the API to some parameters.

    Raises:
        WikidataError: On a network error or an unexpected answer.
    """
    url = f"{API_URL}?{urllib.parse.urlencode(dict(params, format='json'))}"
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT,
                                    context=ssl.create_default_context()) \
                as response:
            data = response.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as error:
        raise WikidataError(f"HTTP {error.code}") from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise WikidataError(str(error)) from error
    if len(data) > MAX_BYTES:
        raise WikidataError("The answer is too large")
    try:
        answer = json.loads(data)
    except ValueError as error:
        raise WikidataError("The answer is not JSON") from error
    if not isinstance(answer, dict):
        raise WikidataError("Unexpected answer")
    if "error" in answer:
        raise WikidataError(str(answer["error"].get("info", answer["error"])))
    return answer


def search_items(text, languages=("en",), limit=10, fetch=fetch_json):
    """Look for the items with a name.

    Args:
        text (str): The name.
        languages (Sequence[str]): Languages of the names and descriptions;
            the first one is used to search.
        limit (int): Most items returned.
        fetch (Callable[[dict], dict]): Reads the API (for tests).

    Returns:
        list[dict]: ``id``, ``label`` and ``description`` of each item.
    """
    if not text or not text.strip():
        return []
    language = _languages(languages)[0]
    answer = fetch({
        "action": "wbsearchentities", "search": text.strip(),
        "language": language, "uselang": language, "type": "item",
        "limit": max(1, min(int(limit), 50)),
    })
    return [{"id": str(found.get("id", "")),
             "label": str(found.get("label", "")),
             "description": str(found.get("description", ""))}
            for found in answer.get("search", [])
            if _ITEM_ID.match(str(found.get("id", "")))]


def _claim_values(claims, prop):
    values = []
    for claim in claims.get(prop, []):
        value = (claim.get("mainsnak", {}).get("datavalue", {}) or {}).get(
            "value")
        if isinstance(value, dict):
            value = value.get("id")
        if isinstance(value, str) and value:
            values.append(value)
    return values


def get_item(item_id, languages=("en",), fetch=fetch_json):
    """Read an item.

    Args:
        item_id (str): The item ("Q456").
        languages (Sequence[str]): Languages of the names, description and
            Wikipedia articles, in order of preference.
        fetch (Callable[[dict], dict]): Reads the API (for tests).

    Returns:
        WikidataItem: The item.

    Raises:
        WikidataError: When it cannot be read.
        ValueError: When the identifier is not one of an item.
    """
    if not _ITEM_ID.match(item_id or ""):
        raise ValueError(f"Not a Wikidata item: {item_id!r}")
    codes = _languages(languages)
    answer = fetch({
        "action": "wbgetentities", "ids": item_id,
        "props": "labels|aliases|descriptions|claims|sitelinks",
        "languages": "|".join(codes),
    })
    data = answer.get("entities", {}).get(item_id)
    if not isinstance(data, dict) or "missing" in data:
        raise WikidataError(f"{item_id} does not exist")
    labels = data.get("labels", {})
    descriptions = data.get("descriptions", {})
    aliases = data.get("aliases", {})
    names = []
    for code in codes:
        if code in labels:
            names.append(labels[code].get("value", ""))
        names.extend(alias.get("value", "") for alias in aliases.get(code, []))
    label = next((labels[code]["value"] for code in codes if code in labels),
                 "")
    description = next((descriptions[code]["value"] for code in codes
                        if code in descriptions), "")
    claims = data.get("claims", {})
    kind = next((KIND_BY_CLASS[value] for value in _claim_values(claims, "P31")
                 if value in KIND_BY_CLASS), "")
    ids = {}
    for prop, key in ID_PROPERTIES.items():
        values = _claim_values(claims, prop)
        if values:
            ids[key] = values[0]
    sitelinks = {}
    for code in codes:
        site = data.get("sitelinks", {}).get(f"{code}wiki")
        if site and site.get("title"):
            sitelinks[code] = site["title"]
    return WikidataItem(id=item_id, label=label, description=description,
                        names=clean_names(names), kind=kind,
                        sitelinks=sitelinks, ids=ids)


def apply_item(entity, item):
    """Copy what an item says into an entity.

    The names go to the imported names (the user's aliases are kept), the
    kind only when the entity has none, and the Wikipedia articles are
    kept as ``wikipedia:<language>`` identifiers. A person never becomes an
    album. When the entity was another item, what came from that one is
    removed.

    Args:
        entity (Entity): The entity; modified.
        item (WikidataItem): The item.

    Returns:
        Entity: The entity.
    """
    entity.imported = dict(entity.imported)
    entity.imported["wikidata"] = clean_names(item.names,
                                              exclude=[entity.name])
    ids = {key: value for key, value in entity.ids.items()
           if not key.startswith("wikipedia:")}
    if ids.get("wikidata") not in (None, item.id):
        ids = {key: value for key, value in ids.items()
               if key not in ID_PROPERTIES.values()}
        entity.description = None
    ids.update(item.ids)
    ids["wikidata"] = item.id
    for code, title in item.sitelinks.items():
        ids[f"wikipedia:{code}"] = title
    entity.ids = ids
    if not entity.kind and item.kind and item.kind != ALBUM_KIND:
        entity.kind = item.kind
    if item.description:
        entity.description = item.description
    return entity


def entity_links(entity, languages=("en",)):
    """Return the links of an entity, from its identifiers.

    Args:
        entity (Entity): The entity.
        languages (Sequence[str]): Wikipedia languages, in order.

    Returns:
        list[tuple[str, str]]: Label and URL of each link.
    """
    links = []
    for code in _languages(languages):
        title = entity.ids.get(f"wikipedia:{code}")
        if title:
            page = urllib.parse.quote(title.replace(" ", "_"), safe="")
            links.append((f"Wikipedia ({code})",
                          f"https://{code}.wikipedia.org/wiki/{page}"))
    for key, (label, pattern) in LINK_PATTERNS.items():
        value = entity.ids.get(key)
        if not value:
            continue
        if key == "website":
            if not value.startswith(("https://", "http://")):
                continue
            label = urllib.parse.urlsplit(value).netloc or value
            links.append((label, value))
        else:
            links.append((label, pattern.format(
                urllib.parse.quote(value, safe=""))))
    return links
