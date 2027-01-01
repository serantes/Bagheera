"""
Copy of the tags, people, comment and rating of an image inside its file.

Bagheera keeps them in the extended attributes of the file and in its own
database, which other programs do not read and which are lost when the image is
sent to somebody or kept in another disk. This writes them in the metadata that
the other programs know, only when the user asks for it.

What other programs wrote is kept, unless the user chooses to replace it. To tell
it from what was exported before, the file also has the list of what Bagheera
added (see _ADDED_TAGS and the others): so a tag that was removed in Bagheera is
also removed from the file the next time, but not one that was already there.

Some programs write the same in several places: digiKam, the tags in seven. Those
that a file has are brought up to date, and only the usual ones are added.

Classes:
    ExportOptions: What the user chose to write.
    Person: A person of an image.
    Wanted: What the metadata of an image should have.
    ExportResult: What was done with an image.

Functions:
    people_by_tag: The entities linked to each tag.
    people_of: The people of an image.
    export_metadata: Write the chosen metadata in an image.
"""
import hashlib
import logging
import os
import re
import xml.etree.ElementTree as ElementTree
from typing import NamedTuple

from .constants import (
    APP_CONFIG, RATING_XATTR_NAME, RAW_IMAGE_EXTENSIONS, XATTR_COMMENT_NAME,
    XATTR_NAME)
from .i18n import i18nc
from .metadatamanager import (
    MetadataManager, _is_jpeg_segment_too_large, _readable_text,
    _staged_metadata_write, open_metadata, save_metadata, split_tags)
from .regionutils import (
    normalize_region_type, region_type_for_tag, region_type_roots,
    resolve_region_tag)
from .xattrmanager import XattrManager
# It also registers the namespace of Bagheera in exiv2.
from .xmpmanager import _erase_xmp, _stored_regions, _write_fields, _xmp_fields
try:
    import exiv2
except ImportError:
    exiv2 = None

logger = logging.getLogger(__name__)

# What was done with an image.
WRITTEN = "written"
UNCHANGED = "unchanged"
UNSUPPORTED = "unsupported"

# What another program wrote, other than what Bagheera has, and was kept.
TAGS = "tags"
PEOPLE = "people"
COMMENT = "comment"
RATING = "rating"

# The lists of full tags: their type, what separates the levels, and whether the
# list is always written or only updated when the file has it.
_TAG_LISTS = (
    ("Xmp.digiKam.TagsList", "xmpSeq", "/", True),
    ("Xmp.lr.hierarchicalSubject", "xmpBag", "|", True),
    ("Xmp.MicrosoftPhoto.LastKeywordXMP", "xmpBag", "/", False),
    ("Xmp.mediapro.CatalogSets", "xmpBag", "|", False))
_ACDSEE_CATEGORIES = "Xmp.acdsee.categories"
_SUBJECT = "Xmp.dc.subject"
_IPTC_KEYWORDS = "Iptc.Application2.Keywords"
_PEOPLE = "Xmp.iptcExt.PersonInImage"
_PEOPLE_DETAILS = "Xmp.iptcExt.PersonInImageWDetails"
_PERSON_NAME = "/iptcExt:PersonName"
_PERSON_ID = "/iptcExt:PersonId"
_DESCRIPTION = "Xmp.dc.description"
_RATING = "Xmp.xmp.Rating"

# What Bagheera added to the lists of the file, the digest of the description
# that it wrote and the rating.
_ADDED_TAGS = "Xmp.bagheera.ExportedTags"
_ADDED_KEYWORDS = "Xmp.bagheera.ExportedKeywords"
_ADDED_PEOPLE = "Xmp.bagheera.ExportedPeople"
_WRITTEN_DESCRIPTION = "Xmp.bagheera.ExportedDescription"
_WRITTEN_RATING = "Xmp.bagheera.ExportedRating"

# Other places for the description and the rating. They are only updated, never
# added: if they had the old value some programs would show it.
_DESCRIPTION_COPIES = (
    "Exif.Image.ImageDescription", "Exif.Photo.UserComment",
    "Iptc.Application2.Caption", "Xmp.tiff.ImageDescription",
    "Xmp.exif.UserComment")
_EXIF_RATING = "Exif.Image.Rating"
_STAR_RATINGS = (_EXIF_RATING, "Xmp.acdsee.rating")
_PERCENT_RATINGS = ("Exif.Image.RatingPercent", "Xmp.MicrosoftPhoto.Rating")
_PERCENTS = (0, 1, 25, 50, 75, 99)  # Those of Windows for each star.

_XMP_ARRAYS = ("XmpBag", "XmpSeq", "XmpAlt")
_MOST_KEYWORD_BYTES = 64  # The limit of IPTC.

# The regions of these types have the name of a person.
_PERSON_REGION_TYPES = ("Face", "Body")

# The characters that XML does not allow, not even escaped.
_NOT_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_WIKIDATA_ID = re.compile(r"Q[1-9][0-9]*")


class ExportOptions(NamedTuple):
    """What the user chose to write.

    Attributes:
        tags (bool): The tags.
        people (bool): The names of the people.
        comment (bool): The comment, as the description.
        rating (bool): The rating.
        replace (bool): Replace what other programs wrote of all that, in the
            images where Bagheera has something.
    """
    tags: bool = False
    people: bool = False
    comment: bool = False
    rating: bool = False
    replace: bool = False


class Person(NamedTuple):
    """A person of an image, with the address that identifies them or None."""
    name: str
    url: str | None = None


class Wanted(NamedTuple):
    """What the metadata of an image should have. None leaves it as it is."""
    tags: list[str] | None = None
    people: list[Person] | None = None
    comment: str | None = None
    rating: int | None = None


class ExportResult(NamedTuple):
    """What was done with an image.

    Attributes:
        status (str): WRITTEN, UNCHANGED or UNSUPPORTED.
        kept (tuple[str, ...]): TAGS, PEOPLE, COMMENT or RATING when the file
            still has something else of another program.
    """
    status: str
    kept: tuple[str, ...] = ()


def _clean(text):
    """Return a text that can be written in XMP."""
    return _NOT_XML.sub("", text).strip()


def _last_level(tag):
    return tag.rsplit("/", 1)[-1]


def people_by_tag(entities):
    """Return the entities linked to each tag.

    Args:
        entities (Iterable[Entity]): The entities of Bagheera Info.

    Returns:
        dict[str, list[Entity]]: The entities by tag, sorted by name.
    """
    linked = {}
    for entity in sorted(entities, key=lambda entity: entity.name.casefold()):
        for tag in entity.tags:
            linked.setdefault(tag, []).append(entity)
    return linked


def people_of(tags, regions, linked):
    """Return the people of an image.

    They are those linked to its tags, those of the tags under the roots of the
    faces and the bodies, and the names of its regions of those types.

    Args:
        tags (Iterable[str]): The tags of the image.
        regions (Iterable[dict]): Its regions, with ``name`` and ``type``.
        linked (dict[str, list[Entity]]): See people_by_tag.

    Returns:
        list[Person]: The people, each one only once.
    """
    tags = list(tags)
    roots = {root for region_type in _PERSON_REGION_TYPES
             for root in region_type_roots(region_type)}
    unrecognized = APP_CONFIG.get("unrecognized_person_tag", "Unrecognized")
    urls = {}  # The addresses of each name: two people may have the same one.

    def add_linked(tag, is_person):
        """Add those of a tag, or of the closest level above that has them."""
        while tag:
            found = [entity for entity in linked.get(tag, ())
                     if entity.kind == "person" or is_person and not entity.kind]
            for entity in found:
                addresses = urls.setdefault(_clean(entity.name), [])
                wikidata = entity.ids.get("wikidata") or ""
                url = f"http://www.wikidata.org/entity/{wikidata}"
                if _WIKIDATA_ID.fullmatch(wikidata) and url not in addresses:
                    addresses.append(url)
            if found:
                return True
            tag = tag.rpartition("/")[0]
        return False

    for tag in tags:
        is_person = region_type_for_tag(tag) in _PERSON_REGION_TYPES
        if tag == unrecognized or add_linked(tag, is_person):
            continue
        # Nor is a person a tag that only groups others, or that of a group.
        if is_person and tag not in roots and tag not in linked and not any(
                other.startswith(tag + "/") for other in tags):
            urls.setdefault(_clean(_last_level(tag)), [])
    for region in regions:
        region_type = normalize_region_type(region.get("type"))
        name = _last_level(region.get("name") or "")
        if region_type not in _PERSON_REGION_TYPES or not name \
                or name == _last_level(unrecognized):
            continue
        tag = resolve_region_tag(region["name"], region_type, tags)
        if not add_linked(tag, True):
            urls.setdefault(_clean(name), [])
    urls.pop("", None)
    return [Person(name, url) for name, found in urls.items()
            for url in found or [None]]


def _read_wanted(path, image, options, linked):
    """Return what the metadata of an image should have.

    Raises:
        OSError, UnicodeDecodeError: Its attributes cannot be read. They are
            not taken for empty ones, which would remove what was exported.
    """
    def attribute(name):
        return XattrManager.read_attribute(path, name) or ""

    tags = people = comment = rating = None
    if options.tags or options.people:
        tags = sorted(split_tags(attribute(XATTR_NAME)))
    if options.people:
        people = people_of(tags, _stored_regions(image, path)[0], linked)
    if options.comment:
        comment = _clean(attribute(XATTR_COMMENT_NAME))
    if options.rating:
        try:
            half_stars = int(attribute(RATING_XATTR_NAME) or 0)
        except ValueError:
            half_stars = 0
        # Most programs only read whole stars. Half a star is not "unrated".
        rating = (min(max(half_stars, 0), 10) + 1) // 2
    return Wanted(
        list(dict.fromkeys(filter(None, map(_clean, tags))))
        if options.tags else None, people, comment, rating)


def _items(xmp, key):
    """Return the items of a list of the XMP data."""
    for datum in xmp:
        if datum.key() == key:
            if datum.typeName() in _XMP_ARRAYS:
                return [datum.toString(i) for i in range(datum.count())]
            return [datum.toString()] if datum.toString() else []
    return []


def _text(container, key):
    """Return the text of a key, or an empty one."""
    return next((datum.toString() for datum in container
                 if datum.key() == key), "")


def _put_items(xmp, key, items, type_name="xmpBag"):
    """Write a list of the XMP data, and return whether it was another one."""
    if items == _items(xmp, key):
        return False
    _erase_xmp(xmp, key)
    if items:
        value = exiv2.XmpArrayValue(getattr(exiv2.TypeId, type_name))
        for item in items:
            value.read(item)
        xmp[key] = value
    return True


def _put_text(xmp, key, text):
    """Write a text of the XMP data, and return whether it was another one."""
    if text == _text(xmp, key):
        return False
    _erase_xmp(xmp, key)
    if text:
        xmp[key] = text
    return True


def _merged(items, wanted, removed):
    """Return a list without what was removed and with what it lacks."""
    kept = [item for item in items if item not in removed]
    return kept + [item for item in wanted if item not in kept]


def _added(wanted, before, added_before):
    """Return which of the wanted items were added by Bagheera."""
    return [item for item in wanted
            if item in added_before or item not in before]


def _read_categories(text):
    """Return the tags of the categories of ACDSee, or None if it is not XML."""
    tags = []

    def walk(parent, path):
        for category in parent:
            tag = path + (category.text or "").strip()
            if category.get("Assigned") == "1":
                tags.append(tag)
            walk(category, tag + "/")

    try:
        walk(ElementTree.fromstring(text), "")
    except ElementTree.ParseError:
        return None
    return tags


def _write_categories(tags):
    """Return some tags as the categories of ACDSee."""
    root = ElementTree.Element("Categories")
    categories = {"": root}
    for tag in tags:
        path = ""
        parent = root
        for level in tag.split("/"):
            path += "/" + level
            if path not in categories:
                categories[path] = ElementTree.SubElement(
                    parent, "Category", Assigned="0")
                categories[path].text = level
            parent = categories[path]
        parent.set("Assigned", "1")
    return ElementTree.tostring(root, encoding="unicode")


def _put_tags(image, tags, replace):
    """Write the tags.

    Returns:
        tuple[bool, bool]: Whether something changed, and whether some tags of
        other programs were kept.
    """
    xmp, iptc = image.xmpData(), image.iptcData()
    replace = replace and bool(tags)
    # The items as they are in the file, which may have a "/" inside a level.
    lists = {key: {item.replace(separator, "/"): item for item in _items(xmp, key)}
             for key, _type_name, separator, _always in _TAG_LISTS}
    before = set().union(*lists.values())
    added = _items(xmp, _ADDED_TAGS)
    removed = (before if replace else set(added)) - set(tags)
    changed = False
    for key, type_name, separator, always in _TAG_LISTS:
        if lists[key] or always:
            # A tag with the separator of the list would be read as two levels.
            merged = [lists[key].get(tag) or tag.replace("/", separator)
                      for tag in _merged(lists[key], tags, removed)
                      if separator == "/" or separator not in tag]
            changed |= _put_items(xmp, key, merged, type_name)
    text = _text(xmp, _ACDSEE_CATEGORIES)
    categories = _read_categories(text) if text else None
    if categories is not None:
        merged = _merged(categories, tags,
                         set(categories) - set(tags) if replace else removed)
        if merged != categories:
            _put_text(xmp, _ACDSEE_CATEGORIES,
                      _write_categories(merged) if merged else "")
            changed = True

    keywords = list(dict.fromkeys(filter(None, map(_last_level, tags))))
    added_keywords = _items(xmp, _ADDED_KEYWORDS)
    subject = _items(xmp, _SUBJECT)
    iptc_keywords = [_readable_text(datum.toString()) for datum in iptc
                     if datum.key() == _IPTC_KEYWORDS]
    keywords_before = {*subject, *iptc_keywords}
    removed_keywords = (keywords_before if replace
                        else set(added_keywords)) - set(keywords)
    changed |= _put_items(xmp, _SUBJECT,
                          _merged(subject, keywords, removed_keywords))
    if iptc_keywords:
        changed |= _put_iptc_keywords(iptc, keywords, removed_keywords)
    if changed:
        # What replaces the rest also belongs to Bagheera from now on.
        _put_items(xmp, _ADDED_TAGS,
                   tags if replace else _added(tags, before, added))
        _put_items(xmp, _ADDED_KEYWORDS, keywords if replace
                   else _added(keywords, keywords_before, added_keywords))
    # The levels above a tag are not other tags.
    others = {tag for tag in before - removed - set(tags)
              if not any(other.startswith(tag + "/") for other in tags)}
    return changed, bool(tags) and bool(others)


def _put_iptc_keywords(iptc, keywords, removed):
    """Update the keywords of IPTC, and return whether something changed.

    They are a copy of those of XMP for old programs, which some photos have.
    """
    keywords = [keyword for keyword in keywords
                if len(keyword.encode("utf-8")) <= _MOST_KEYWORD_BYTES]

    def read():
        texts = [datum.toString() for datum in iptc
                 if datum.key() == _IPTC_KEYWORDS]
        return texts, _merged(texts, keywords, removed)

    texts, merged = read()
    if merged == texts:
        return False
    if not all(map(str.isascii, merged)):
        MetadataManager._declare_iptc_utf8(iptc)
        texts, merged = read()  # Those in another encoding are other texts now.
    MetadataManager._erase_key(iptc, exiv2.IptcKey, _IPTC_KEYWORDS, len(texts))
    for keyword in merged:
        datum = exiv2.Iptcdatum(exiv2.IptcKey(_IPTC_KEYWORDS))
        datum.setValue(keyword)
        iptc.add(datum)
    return True


def _details_name(fields):
    """Return the name of an item of the list of people with details."""
    text = re.split(r', (?=lang=")', fields.get(_PERSON_NAME, (None, ""))[1])[0]
    return re.sub(r'^lang="[^"]*" ', "", text)


def _put_people(image, people, replace):
    """Write the names of the people.

    Returns:
        tuple[bool, bool]: Whether something changed, and whether some people
        of other programs were kept.
    """
    xmp = image.xmpData()
    names = list(dict.fromkeys(person.name for person in people))
    replace = replace and bool(names)
    added = _items(xmp, _ADDED_PEOPLE)
    listed = _items(xmp, _PEOPLE)
    details = [{field: value for field, value in fields.items() if field}
               for fields in _xmp_fields(xmp, _PEOPLE_DETAILS).values()]
    before = {*listed, *map(_details_name, details)}
    removed = (before if replace else set(added)) - set(names)
    changed = _put_items(xmp, _PEOPLE, _merged(listed, names, removed))

    # Those of Bagheera only have a name that it added and an address.
    others = [fields for fields in details
              if not (fields.keys() <= {_PERSON_NAME, _PERSON_ID}
                      and _details_name(fields) in added)
              and not (replace and _details_name(fields) in removed)]
    known = set(map(_details_name, others))
    wanted = others + [
        {_PERSON_NAME: ("LangAlt", f'lang="x-default" {person.name}'),
         _PERSON_ID: ("XmpBag", [person.url])}
        for person in people if person.url and person.name not in known]
    if wanted != details:
        _erase_xmp(xmp, _PEOPLE_DETAILS)
        if wanted:
            xmp[_PEOPLE_DETAILS] = exiv2.XmpTextValue('type="Bag"')
            for position, fields in enumerate(wanted, 1):
                _write_fields(xmp, f"{_PEOPLE_DETAILS}[{position}]", [
                    (field, *value) for field, value in fields.items()])
        changed = True
    if changed:
        _put_items(xmp, _ADDED_PEOPLE,
                   names if replace else _added(names, before, added))
    return changed, bool(names) and bool(before - removed - set(names))


def _digest(text):
    return hashlib.blake2b(text.encode("utf-8"), digest_size=16).hexdigest()


def _put_comment(image, comment, replace):
    """Write the comment as the description.

    Returns:
        tuple[bool, bool]: Whether something changed, and whether the
        description of another program was kept.
    """
    xmp = image.xmpData()
    texts = {}
    for datum in xmp:
        if datum.key() == _DESCRIPTION:
            texts = (dict(datum.value()) if datum.typeName() == "LangAlt"
                     else {"x-default": datum.toString()})
    # Without a default text programs show the first one.
    old = texts.get("x-default") or next(iter(texts.values()), "")
    if old == comment:
        return False, False
    is_ours = bool(old) and _text(xmp, _WRITTEN_DESCRIPTION) == _digest(old)
    if old and not is_ours and not (replace and comment):
        return False, bool(comment)
    if comment:
        texts = {"x-default": comment,
                 **{language: text for language, text in texts.items()
                    if language != "x-default"}}
    else:
        texts.pop("x-default", None)
    _erase_xmp(xmp, _DESCRIPTION)
    if texts:
        xmp[_DESCRIPTION] = exiv2.LangAltValue(texts)
    _put_text(xmp, _WRITTEN_DESCRIPTION, comment and _digest(comment))

    if old:
        _update_description_copies(image, old, comment)
    return True, False


def _update_description_copies(image, old, new):
    """Change the copies of a description, or remove them if it is empty.

    Those with another text are left as they are.
    """
    containers = {"Exif": (image.exifData(), exiv2.ExifKey),
                  "Iptc": (image.iptcData(), exiv2.IptcKey),
                  "Xmp": (image.xmpData(), exiv2.XmpKey)}
    for key in _DESCRIPTION_COPIES:
        container, key_class = containers[key.partition(".")[0]]
        datum = next((datum for datum in container if datum.key() == key), None)
        if datum is None:
            continue
        value = datum.value()
        texts = dict(value) if isinstance(value, exiv2.LangAltValue) else {}
        if texts:
            text = texts.pop("x-default", "")
        elif isinstance(value, exiv2.CommentValue):
            text = value.comment().rstrip("\0 ")
        else:
            text = _readable_text(datum.toString())
        if text != old:
            continue
        del datum, value  # They are not valid after changing the container.
        if texts or key.startswith("Xmp."):
            _erase_xmp(container, key)
            if new:
                texts = {"x-default": new, **texts}
            if texts:
                container[key] = exiv2.LangAltValue(texts)
        elif not new:
            MetadataManager._erase_key(container, key_class, key, 1)
        elif key == "Exif.Photo.UserComment":
            charset = "Ascii" if new.isascii() else "Unicode"
            container[key] = exiv2.CommentValue(f"charset={charset} {new}")
        else:
            if key.startswith("Iptc.") and not new.isascii():
                MetadataManager._declare_iptc_utf8(container)
            container[key] = new


def _stars(text):
    """Return a rating as a number, or 0 when there is none."""
    try:
        value = float(text)
    except ValueError:
        return 0
    return int(value) if value.is_integer() else value


def _put_rating(image, rating, replace):
    """Write the rating.

    Returns:
        tuple[bool, bool]: Whether something changed, and whether the rating
        of another program was kept.
    """
    xmp, exif = image.xmpData(), image.exifData()
    text = _text(xmp, _RATING)
    old = _stars(text) or _stars(_text(exif, _EXIF_RATING))
    if old == rating and (_stars(text) or not rating):
        return False, False
    is_ours = bool(old) and _text(xmp, _WRITTEN_RATING) == str(old)
    if old and old != rating and not is_ours and not (replace and rating):
        return False, bool(rating)
    _put_text(xmp, _RATING, str(rating) if rating else "")
    # One that only EXIF had was not written by Bagheera.
    _put_text(xmp, _WRITTEN_RATING,
              str(rating) if rating and (old != rating or is_ours) else "")
    for container in (exif, xmp):
        for datum in container:
            if datum.key() in _STAR_RATINGS:
                datum.setValue(str(rating))
            elif datum.key() in _PERCENT_RATINGS:
                datum.setValue(str(_PERCENTS[rating]))
    return True, False


def _put_wanted(image, wanted, replace):
    """Change the metadata of an opened image.

    Args:
        image (exiv2.Image): The image. It is not saved.
        wanted (Wanted): What it should have.
        replace (bool): See ExportOptions.

    Returns:
        tuple[bool, tuple[str, ...]]: Whether something changed, and what was
        kept (see ExportResult).
    """
    changed = False
    kept = []
    for name, value, put in ((TAGS, wanted.tags, _put_tags),
                             (PEOPLE, wanted.people, _put_people),
                             (COMMENT, wanted.comment, _put_comment),
                             (RATING, wanted.rating, _put_rating)):
        if value is not None:
            is_written, is_kept = put(image, value, replace)
            changed |= is_written
            if is_kept:
                kept.append(name)
    return changed, tuple(kept)


def export_metadata(path, options, linked, rewrites=None, before_writing=None):
    """Write the chosen metadata in an image.

    The file is only written when something changes, and it keeps its date.

    Args:
        path (str): The path to the image file.
        options (ExportOptions): What to write.
        linked (dict[str, list[Entity]]): See people_by_tag.
        rewrites (list[FileRewrite] | None): Gets what was written, for
            filerewrites.keep_calculated_data.
        before_writing (Callable[[str], None] | None): Called with the path
            when the file is going to be changed. Unlike the other writers of
            metadata this one does not call mark_app_modified(), which only the
            interface thread can do.

    Returns:
        ExportResult: What was done.

    Raises:
        RuntimeError: exiv2 is not available.
        Exception: The image cannot be read or written.
    """
    if exiv2 is None:
        raise RuntimeError("exiv2 library not available")
    # The originals of a camera are never written.
    if os.path.splitext(path)[1].lower() in RAW_IMAGE_EXTENSIONS:
        return ExportResult(UNSUPPORTED)
    try:
        image = open_metadata(path, exiv2, need_xmp=True)
    except exiv2.Exiv2Error as error:
        if error.code == exiv2.ErrorCode.kerFileContainsUnknownImageType:
            return ExportResult(UNSUPPORTED)
        raise
    if image.checkMode(exiv2.MetadataId.Xmp) != exiv2.AccessMode.ReadWrite:
        return ExportResult(UNSUPPORTED)
    wanted = _read_wanted(path, image, options, linked)
    changed, kept = _put_wanted(image, wanted, options.replace)
    if not changed:
        return ExportResult(UNCHANGED, kept)
    if before_writing is not None:
        before_writing(path)
    try:
        with _staged_metadata_write(path, exiv2, rewrites=rewrites) as temporary:
            image = open_metadata(temporary, exiv2, need_xmp=True)
            _put_wanted(image, wanted, options.replace)
            save_metadata(image)
    except Exception as error:
        if _is_jpeg_segment_too_large(error):
            raise OSError(i18nc(
                "@info",
                "Metadata size limit exceeded for '%1'. This JPEG file has too much existing metadata (XMP) to save more.",
                os.path.basename(path))) from error
        raise
    return ExportResult(WRITTEN, kept)
