"""
GPS Metadata Module for Bagheera.

The position of a photo may be written in three places: the GPS tags of EXIF,
their copy in XMP (``Xmp.exif.GPS*``) and the locations of the IPTC standard.
Some programs read EXIF first, and others, such as digiKam, XMP first, so a
position changed or removed in only one of them is still seen elsewhere.

The functions work with the metadata of an image already opened with exiv2;
opening and saving it is the task of :mod:`metadatamanager`.

Functions:
    read_position: Return the coordinates of a photo.
    write_position: Write the coordinates of a photo.
    clear_position: Remove everything that tells the position of a photo.
    read_place_names: Return the names of the place of a photo.
    clear_place_names: Remove the names of the place of a photo.
"""
import math
import re

_EXIF_PREFIX = "Exif.GPSInfo."
_XMP_PREFIX = "Xmp.exif."
_XMP_GPS_PREFIX = "Xmp.exif.GPS"
_DATUM = "WGS-84"
_VERSION = "2 3 0 0"

# Farther than this the photo is in another place, and what the receiver noted
# about the old one (altitude, satellites, precision...) is no longer true.
# digiKam uses the same distance.
SAME_PLACE_METERS = 100
_EARTH_RADIUS_METERS = 6371008.8

# When the photo was taken and where the camera pointed do not depend on the
# position, so they are kept when it changes.
_KEPT_WHEN_MOVED = frozenset((
    "GPSVersionID", "GPSDateStamp", "GPSTimeStamp", "GPSImgDirection",
    "GPSImgDirectionRef"))

# A ten-thousandth of a second of arc is 3 mm, and a millionth of a minute 2 mm.
_SECOND_PARTS = 10000
_MINUTE_PARTS = 1000000

_LOCATION_CREATED = "Xmp.iptcExt.LocationCreated"
_LOCATION_SHOWN = "Xmp.iptcExt.LocationShown"
_GPS_NAME = re.compile(r"gps|latitude$|longitude$", re.IGNORECASE)
_XMP_COORDINATE = re.compile(
    r"\s*(\d+(?:\.\d+)?)(?:\s*,\s*(\d+(?:\.\d+)?))?(?:\s*,\s*(\d+(?:\.\d+)?))?"
    r"\s*([NSEW])?\s*", re.IGNORECASE)

# From the smallest place to the largest, the order in which they are shown.
_IPTC_PLACE_KEYS = tuple(
    f"Iptc.Application2.{name}" for name in (
        "LocationName", "SubLocation", "City", "ProvinceState", "CountryName",
        "LocationCode", "CountryCode"))
_XMP_PLACE_KEYS = (
    "Xmp.iptc.Location", "Xmp.photoshop.City", "Xmp.photoshop.State",
    "Xmp.photoshop.Country", "Xmp.iptc.CountryCode")
_PLACE_FIELDS = (
    "LocationName", "Sublocation", "City", "ProvinceState", "CountryName",
    "WorldRegion")
_CODE_KEYS = frozenset((
    "Iptc.Application2.LocationCode", "Iptc.Application2.CountryCode",
    "Xmp.iptc.CountryCode"))

# Some Samsung cameras also keep the place in the notes of the maker: the city
# and the country (0x30, 0x31), the point of interest (0x32) and copies of them.
_SAMSUNG_PREFIX = "Exif.Samsung2."
_SAMSUNG_NAME_TAGS = (0x32, 0x31, 0x30)
_SAMSUNG_PLACE_TAGS = frozenset((0x30, 0x31, 0x32, 0x33, 0x34, 0x36))


def _texts(container, is_read):
    """Return the texts of the keys that a function chooses.

    Only those are turned into text: the notes of some cameras take long.
    """
    texts = {}
    for datum in container:
        key = datum.key()
        if is_read(key):
            # The first one of those repeated.
            texts.setdefault(key, datum.toString())
    return texts


def _gps_texts(container, prefix):
    """Return the texts of the GPS tags of EXIF or XMP."""
    return _texts(container, lambda key: key.startswith(prefix))


def _erase(container, key_class, is_erased):
    """Erase the keys that a function chooses, also the repeated ones."""
    # From the last one: XMP does not allow gaps in the arrays.
    for key in reversed([datum.key() for datum in container]):
        if is_erased(key):
            position = container.findKey(key_class(key))
            if position != container.end():
                container.erase(position)


def _checked(lat, lon):
    """Return the coordinates, or None when they are not on the Earth."""
    if lat is None or lon is None:
        return None
    # Written so that NaN does not pass.
    return (lat, lon) if abs(lat) <= 90 and abs(lon) <= 180 else None


def _exif_degrees(text, reference, negative):
    """Return the degrees of an EXIF coordinate such as '48/1 15/1 30/1'."""
    parts = (text or "").split()
    if len(parts) != 3:
        return None
    values = []
    for part in parts:
        numerator, _slash, denominator = part.partition("/")
        try:
            values.append(float(numerator) / float(denominator or 1))
        except ZeroDivisionError:
            # 0/0 is an unknown value: without degrees there is no position,
            # and without minutes or seconds it is only less precise.
            if not values:
                return None
            values.append(0.0)
        except ValueError:
            return None
    degrees = values[0] + values[1] / 60 + values[2] / 3600
    return -degrees if _is_negative(reference, negative) else degrees


def _xmp_degrees(text, reference, negative):
    """Return the degrees of an XMP coordinate such as '48,15.5N'."""
    match = _XMP_COORDINATE.fullmatch(text or "")
    if match is None:
        return None
    *values, letter = match.groups()
    reference = letter or reference
    if not reference:
        return None
    degrees = sum(float(value or 0) / 60 ** i for i, value in enumerate(values))
    return -degrees if _is_negative(reference, negative) else degrees


def _is_negative(reference, negative):
    """True if a reference such as 'S' or 'South' is the negative one."""
    return (reference or "").strip()[:1].upper() == negative


def _position(texts, prefix, to_degrees):
    """Return the coordinates written under a prefix, or None."""
    return _checked(*(
        to_degrees(texts.get(f"{prefix}{name}"), texts.get(f"{prefix}{name}Ref"),
                   negative)
        for name, negative in (("GPSLatitude", "S"), ("GPSLongitude", "W"))))


def read_position(exif, xmp):
    """Return the coordinates of a photo, those of EXIF first.

    Args:
        exif: The EXIF data of the image.
        xmp: The XMP data of the image.

    Returns:
        tuple[float, float] | None: Latitude and longitude in decimal degrees,
        or None when the photo has no valid coordinates.
    """
    return (_position(_gps_texts(exif, _EXIF_PREFIX), _EXIF_PREFIX, _exif_degrees)
            or _position(_gps_texts(xmp, _XMP_GPS_PREFIX), _XMP_PREFIX,
                         _xmp_degrees))


def normalize_position(lat, lon):
    """Return valid coordinates, with the longitude between -180 and 180.

    A map that was moved around the Earth gives longitudes such as 190.

    Raises:
        ValueError: When they are not coordinates.
    """
    lat, lon = float(lat), float(lon)
    if math.isfinite(lon) and abs(lon) > 180:
        lon = (lon + 180) % 360 - 180
    if _checked(lat, lon) is None:
        raise ValueError(f"invalid coordinates: {lat}, {lon}")
    return lat, lon


def _distance(one, other):
    """Return the meters between two positions."""
    lat1, lon1, lat2, lon2 = map(math.radians, (*one, *other))
    chord = (math.sin((lat2 - lat1) / 2) ** 2
             + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 2 * _EARTH_RADIUS_METERS * math.asin(math.sqrt(min(1.0, chord)))


def _exif_coordinate(degrees):
    """Return a coordinate as the three rational numbers of EXIF."""
    # Rounding the total, and not the seconds, never gives 60 seconds.
    minutes, parts = divmod(
        round(abs(degrees) * 3600 * _SECOND_PARTS), 60 * _SECOND_PARTS)
    return f"{minutes // 60}/1 {minutes % 60}/1 {parts}/{_SECOND_PARTS}"


def _xmp_coordinate(degrees, letter):
    """Return a coordinate as the degrees and minutes of XMP."""
    whole, parts = divmod(
        round(abs(degrees) * 60 * _MINUTE_PARTS), 60 * _MINUTE_PARTS)
    return f"{whole},{parts // _MINUTE_PARTS}.{parts % _MINUTE_PARTS:06d}{letter}"


def write_position(exiv2, exif, xmp, lat, lon):
    """Write the coordinates of a photo, and forget those it had.

    The copy in XMP is changed only when there is one. When the photo moves to
    another place, what was noted about the old one is removed.

    Args:
        exiv2: The exiv2 module.
        exif: The EXIF data of the image.
        xmp: The XMP data of the image.
        lat (float): Latitude in decimal degrees, negative to the south.
        lon (float): Longitude in decimal degrees, negative to the west.

    Raises:
        ValueError: When they are not coordinates.
    """
    lat, lon = normalize_position(lat, lon)
    letters = "S" if lat < 0 else "N", "W" if lon < 0 else "E"
    old_exif = _gps_texts(exif, _EXIF_PREFIX)
    old_xmp = _gps_texts(xmp, _XMP_GPS_PREFIX)
    position = (_position(old_exif, _EXIF_PREFIX, _exif_degrees)
                or _position(old_xmp, _XMP_PREFIX, _xmp_degrees))
    is_moved = (position is None
                or _distance(position, (lat, lon)) > SAME_PLACE_METERS)
    in_xmp = any(f"{_XMP_PREFIX}{name}" in old_xmp
                 for name in ("GPSLatitude", "GPSLongitude"))
    if is_moved:
        _erase(exif, exiv2.ExifKey, lambda key: (
            key.startswith(_EXIF_PREFIX)
            and key.removeprefix(_EXIF_PREFIX) not in _KEPT_WHEN_MOVED))
        _erase(xmp, exiv2.XmpKey, lambda key: (
            key.startswith(_XMP_GPS_PREFIX)
            and key.removeprefix(_XMP_PREFIX) not in _KEPT_WHEN_MOVED))
        _erase_coordinates(exiv2, xmp, _LOCATION_CREATED)

    for name, degrees, letter in zip(
            ("GPSLatitude", "GPSLongitude"), (lat, lon), letters):
        exif[f"{_EXIF_PREFIX}{name}"] = _exif_coordinate(degrees)
        exif[f"{_EXIF_PREFIX}{name}Ref"] = letter
        if in_xmp:
            xmp[f"{_XMP_PREFIX}{name}"] = _xmp_coordinate(degrees, letter)
            # It is not in the standard, but some programs write it.
            if f"{_XMP_PREFIX}{name}Ref" in old_xmp:
                xmp[f"{_XMP_PREFIX}{name}Ref"] = letter
    exif[f"{_EXIF_PREFIX}GPSMapDatum"] = _DATUM
    if in_xmp:
        xmp[f"{_XMP_PREFIX}GPSMapDatum"] = _DATUM
    if f"{_EXIF_PREFIX}GPSVersionID" not in old_exif:
        # EXIF requires it in every image with GPS tags.
        exif[f"{_EXIF_PREFIX}GPSVersionID"] = _VERSION


def _is_gps_key(key):
    """True if an XMP key, or the structure that holds it, is a GPS one."""
    path = key.split(".", 2)[-1]
    return any(_GPS_NAME.match(name.rpartition(":")[2])
               for name in path.split("/"))


def _erase_coordinates(exiv2, xmp, root=None):
    """Erase the GPS keys of XMP, or only those inside a structure."""
    _erase(xmp, exiv2.XmpKey, lambda key: _is_gps_key(key) and (
        root is None or _is_inside(key, root)))
    for location in (_LOCATION_CREATED, _LOCATION_SHOWN):
        texts = _texts(xmp, lambda key: _is_inside(key, location))
        if all(text.startswith("type=") for text in texts.values()):
            # Only the empty list is left.
            _erase(xmp, exiv2.XmpKey, lambda key: _is_inside(key, location))


def _is_inside(key, root):
    """True if an XMP key is a structure or a part of it."""
    return key == root or key.startswith((root + "/", root + "["))


def clear_position(exiv2, exif, xmp):
    """Remove everything that tells the position of a photo.

    All the GPS tags are removed, whatever program wrote them, and not only the
    coordinates: the name of the area or the coordinates of the destination
    tell it too. The names of the place are removed by clear_place_names().

    Args:
        exiv2: The exiv2 module.
        exif: The EXIF data of the image.
        xmp: The XMP data of the image.
    """
    _erase(exif, exiv2.ExifKey, lambda key: key.startswith(_EXIF_PREFIX))
    _erase_coordinates(exiv2, xmp)


def _is_place_key(key):
    """True if a key keeps the name of the place of the photo."""
    return (key in _IPTC_PLACE_KEYS or key in _XMP_PLACE_KEYS
            or _is_inside(key, _LOCATION_CREATED)
            or _is_inside(key, _LOCATION_SHOWN))


def _samsung_places(exif):
    """Yield the tags of a Samsung camera that keep the place."""
    # One at a time: exiv2 crashes when a tag outlives its image.
    for datum in exif:
        if (datum.key().startswith(_SAMSUNG_PREFIX)
                and datum.tag() in _SAMSUNG_PLACE_TAGS
                and datum.typeName() in ("Ascii", "Undefined")):
            yield datum


def _samsung_names(exif):
    """Return the names noted by a Samsung camera, from smallest to largest."""
    names = {}
    for datum in _samsung_places(exif):
        value = datum.value()
        # Country, region and city are in one tag, filled with zeros.
        parts = bytes(value.data()).decode("utf-8", "replace").split("\0")
        names[datum.tag()] = [
            part for part in reversed(parts) if len(part) > 1
            and part.isprintable() and any(map(str.isalpha, part))]
    return [name for tag in _SAMSUNG_NAME_TAGS for name in names.get(tag, ())]


def read_place_names(exif, iptc, xmp):
    """Return the names of the place of a photo, from smallest to largest.

    Args:
        exif: The EXIF data of the image.
        iptc: The IPTC data of the image.
        xmp: The XMP data of the image.

    Returns:
        list[str]: The names, without those repeated in several formats. The
        codes are only returned when there are no names.
    """
    names, codes = {}, {}

    def add(text, is_code):
        text = text.strip()
        if text and not text.startswith("type="):
            (codes if is_code else names).setdefault(text.casefold(), text)

    for container, keys in ((iptc, _IPTC_PLACE_KEYS), (xmp, _XMP_PLACE_KEYS)):
        texts = _texts(container, lambda key: key in keys)
        for key in keys:
            add(texts.get(key, ""), key in _CODE_KEYS)
    locations = _texts(xmp, lambda key: not _is_gps_key(key) and (
        _is_inside(key, _LOCATION_CREATED) or _is_inside(key, _LOCATION_SHOWN)))
    for field in _PLACE_FIELDS:
        for key in [key for key in locations if f"/iptcExt:{field}" in key]:
            add(_without_language(locations.pop(key)), False)
    for text in locations.values():
        add(_without_language(text), True)
    for text in _samsung_names(exif):
        add(text, False)
    return list((names or codes).values())


def _without_language(text):
    """Return the first text of a value such as 'lang="x-default" Springfield'."""
    match = re.match(r'lang="[^"]*"\s*(.*?)(?:, lang="|$)', text, re.DOTALL)
    return match.group(1) if match else text


def clear_place_names(exiv2, exif, iptc, xmp):
    """Remove the names of the place of a photo.

    Args:
        exiv2: The exiv2 module.
        exif: The EXIF data of the image.
        iptc: The IPTC data of the image.
        xmp: The XMP data of the image.
    """
    _erase(iptc, exiv2.IptcKey, _is_place_key)
    _erase(xmp, exiv2.XmpKey, _is_place_key)
    for datum in _samsung_places(exif):
        # With the same size, the rest of the notes stays where it was.
        size = datum.size()
        datum.setValue(exiv2.AsciiValue("\0" * size) if datum.typeName() == "Ascii"
                       else exiv2.DataValue(bytes(size)))
