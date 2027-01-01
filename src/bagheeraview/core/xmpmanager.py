"""
XMP Manager Module for Bagheera.

This module provides a dedicated class for handling XMP metadata, specifically
for reading and writing regions information compliant with the Metadata
Working Group (MWG) standard. It relies on the `exiv2` library for all
metadata operations.

The standard keeps the regions relative to the stored image, before its EXIF
orientation is applied, and the rest of Bagheera works with the image as it is
shown: load_regions and write_regions convert them. Up to version 2.1,
Bagheera wrote them relative to the image shown. Those regions are told apart
when they are read (see _follows_standard) and the next write corrects them;
bagheeraview.fixregions corrects many files at once.

The MWG standard only allows some types of regions, and digiKam takes any MWG
region for a face. The bodies, the objects and the landmarks are written in the
list of regions of the IPTC standard (Iptc4xmpExt:ImageRegion), with a type of
Bagheera. Up to version 2.1 they were MWG regions: they are still read, and the
next write moves them. The IPTC regions of other programs are kept, not shown.

digiKam keeps a second copy of the faces, in the format of Microsoft
(MP:RegionInfo), and reads it before the MWG regions. When a file has it, it
is kept in step with the regions.

Classes:
    XmpManager: A class with static methods to interact with XMP metadata.

Functions:
    add_regions_saved_listener: Be notified after regions are written.
    remove_regions_saved_listener: Stop being notified.
    notify_regions_saved: Tell the listeners that the regions of a file changed.

Dependencies:
    - python-exiv2: The Python binding for the exiv2 library. The module will
      gracefully handle its absence by disabling its functionality.
    - metadatamanager._staged_metadata_write: Prepare writes before updating
      the original file.
"""
import os
import re
import logging
import weakref
from .constants import DEFAULT_REGION_TYPE, RAW_IMAGE_EXTENSIONS
from .metadatamanager import (
    warn_without_baloo, mark_app_modified, _is_jpeg_segment_too_large,
    _staged_metadata_write, open_metadata, save_metadata)
from .regionutils import normalize_region_type, shown_region, stored_region
from .i18n import i18nc
try:
    import exiv2
except ImportError:
    exiv2 = None

logger = logging.getLogger(__name__)

_REGIONS_KEY = "Xmp.mwg-rs.Regions"
_REGION_LIST_KEY = _REGIONS_KEY + "/mwg-rs:RegionList"
_DIMENSIONS_KEY = _REGIONS_KEY + "/mwg-rs:AppliedToDimensions"
_AREA = "/mwg-rs:Area"

# The regions whose type the MWG standard does not allow.
_IPTC_LIST_KEY = "Xmp.iptcExt.ImageRegion"
_IPTC_BOUNDARY = "/iptcExt:RegionBoundary"
_IPTC_NAME = "/iptcExt:Name"
_IPTC_CONTENT = "/iptcExt:rCtype"
_IPTC_LANGUAGE = 'lang="x-default" '
_REGION_TYPE_URN = "urn:bagheera:region-type:"
# Their types, with the one of the IPTC vocabulary that means the same. An
# object or a landmark can be many things there, so they have none.
_IPTC_TYPES = {
    "Body": "http://cv.iptc.org/newscodes/imageregiontype/human",
    "Object": None,
    "Landmark": None,
}
# IPTC keeps the corner of a region and the rest the center. These decimals
# give back the same center after converting it twice.
_CORNER_DECIMALS = 15
_CENTER_DECIMALS = 12

# The copy of the faces in the format of Microsoft.
_MP_KEY = "Xmp.MP.RegionInfo"
_MP_LIST_KEY = _MP_KEY + "/MPRI:Regions"
_MP_RECTANGLE = "/MPReg:Rectangle"
_MP_NAME = "/MPReg:PersonDisplayName"

# Written with the regions, to know that they are relative to the stored
# image (see _follows_standard).
_FRAME_KEY = "Xmp.bagheera.RegionsRelativeTo"
_STORED_FRAME = "StoredImage"

# Two boxes that differ less than this are the same one written by two
# programs, which keep a different number of decimals.
_SAME_BOX = 0.002

if exiv2 is not None:
    exiv2.XmpProperties.registerNs("urn:bagheera:xmp:1.0#", "bagheera")

# Callables notified with (path, regions) after a successful region write.
# Bound methods are held through weak references so a listener does not
# keep its object alive.
_regions_saved_listeners = []


def _listener_ref(listener):
    if hasattr(listener, "__self__") and hasattr(listener, "__func__"):
        return weakref.WeakMethod(listener)
    return lambda: listener


def add_regions_saved_listener(listener):
    """Register a callable notified after regions are written to a file.

    The listener is called as ``listener(path, regions)`` from the thread
    that wrote the regions, with a copy of the region dictionaries. Every
    region write of the application goes through XmpManager.save_regions,
    so this is the single place where region changes can be observed.

    Args:
        listener (Callable[[str, list], None]): The callable. A bound
            method is referenced weakly.
    """
    remove_regions_saved_listener(listener)
    _regions_saved_listeners.append(_listener_ref(listener))


def remove_regions_saved_listener(listener):
    """Unregister a callable added with add_regions_saved_listener."""
    _regions_saved_listeners[:] = [
        ref for ref in _regions_saved_listeners
        if ref() is not None and ref() != listener]


def notify_regions_saved(path, regions):
    """Call the registered listeners; a failing listener is logged."""
    for ref in list(_regions_saved_listeners):
        listener = ref()
        if listener is None:
            remove_regions_saved_listener(None)
            continue
        try:
            listener(path, [dict(region) for region in regions or ()])
        except RuntimeError:
            # The listener's Qt object was deleted.
            _regions_saved_listeners[:] = [
                r for r in _regions_saved_listeners if r is not ref]
        except Exception:
            logger.exception("Regions saved listener failed for %s", path)


def _xmp_fields(xmp, list_key):
    """Return the items of an XMP list of structures.

    Args:
        xmp (Iterable): The XMP data of an image.
        list_key (str): The key of the list.

    Returns:
        dict[int, dict[str, tuple]]: For each position of the list, the
        ``(type name, value)`` of each field by the rest of its key. The
        value is a text, or a list of them in an array. Only plain Python
        objects, which outlive the image.
    """
    item_key = re.compile(re.escape(list_key) + r"\[(\d+)\](.*)", re.DOTALL)
    items = {}
    for datum in xmp:
        match = item_key.fullmatch(datum.key())
        if match is None:
            continue
        type_name = datum.typeName()
        if type_name in ("XmpBag", "XmpSeq", "XmpAlt"):
            value = [datum.toString(i) for i in range(datum.count())]
        else:
            value = datum.toString()
        items.setdefault(int(match[1]), {})[match[2]] = (type_name, value)
    return dict(sorted(items.items()))


def _xmp_value(type_name, value):
    """Build the exiv2 value of a field returned by _xmp_fields."""
    if type_name == "LangAlt":
        result = exiv2.LangAltValue()
        for item in re.split(r', (?=lang=")', value):
            result.read(item)
        return result
    if isinstance(value, list):
        result = exiv2.XmpArrayValue(getattr(
            exiv2.TypeId, type_name[0].lower() + type_name[1:]))
        for item in value:
            result.read(item)
        return result
    return exiv2.XmpTextValue(value)


def _erase_xmp(xmp, *roots):
    """Erase the keys of some structures, with everything inside them."""
    keys = [datum.key() for datum in xmp]
    for key in reversed(keys):
        if any(key == root or key.startswith((root + "/", root + "["))
               for root in roots):
            position = xmp.findKey(exiv2.XmpKey(key))
            if position != xmp.end():
                xmp.erase(position)


def _xmp_text(xmp, key):
    """Return the text of an XMP key, or None when it is missing."""
    return next((datum.toString() for datum in xmp if datum.key() == key), None)


def _applied_dimensions(xmp):
    """Return the image size noted with the regions, or None."""
    try:
        size = tuple(int(float(_xmp_text(xmp, f"{_DIMENSIONS_KEY}/stDim:{side}")))
                     for side in "wh")
    except (TypeError, ValueError, OverflowError):
        return None
    return size if min(size) > 0 else None


def _image_size(image):
    """Return the size of the stored image, or None when it is unknown."""
    size = image.pixelWidth(), image.pixelHeight()
    return size if min(size) > 0 else None


def _shown_orientation(image, path):
    """Return the EXIF orientation that the viewer applies to an image.

    Qt ignores the one of the other formats, so their regions are relative to
    the stored image both in the file and in the viewer.
    """
    if image.mimeType() not in ("image/jpeg", "image/tiff") and \
            os.path.splitext(path)[1].lower() not in RAW_IMAGE_EXTENSIONS:
        return 1
    for datum in image.exifData():
        if datum.key() == "Exif.Image.Orientation":
            try:
                orientation = int(datum.toString())
            except ValueError:
                return 1
            return orientation if 1 <= orientation <= 8 else 1
    return 1


def _is_circle(fields):
    """True if a region is a circle or a point, which Bagheera cannot show."""
    return not {_AREA + "/stArea:w", _AREA + "/stArea:h"} & fields.keys() and (
        _AREA + "/stArea:d" in fields
        or {_AREA + "/stArea:x", _AREA + "/stArea:y"} <= fields.keys())


def _region_from_fields(fields, size):
    """Build a region from the fields of an item of the region list.

    Args:
        fields (dict): The fields (see _xmp_fields).
        size (tuple[int, int] | None): The size that the values in pixels
            are relative to.

    Returns:
        dict | None: The region, relative to the stored image, or None when
        its area is incomplete. What Bagheera does not use is in ``extra``.
    """
    values = {suffix: value for suffix, (_type, value) in fields.items()}
    region = {}
    if "/mwg-rs:Name" in values:
        region['name'] = values.pop("/mwg-rs:Name")
    for side in "xywh":
        value = values.pop(f"{_AREA}/stArea:{side}", None)
        if value is None:
            return None
        region[side] = float(value)
    if values.pop(_AREA + "/stArea:unit", None) == "pixel" and size:
        for side, length in zip("xywh", size * 2):
            region[side] /= length
    if "/mwg-rs:Type" in values:
        region['type'] = values.pop("/mwg-rs:Type")
    extra = [(suffix, *fields[suffix]) for suffix in values
             if suffix not in ("", _AREA)]
    if extra:
        region['extra'] = extra
    return region


def _is_iptc_type(region_type):
    return normalize_region_type(region_type) in _IPTC_TYPES


def _in_file_order(regions):
    """Return the regions in the order in which a file gives them back."""
    return sorted(regions, key=lambda region: _is_iptc_type(region.get('type')))


def _content_type(region_type):
    """Return the fields that say the type of an IPTC region."""
    fields = [
        (_IPTC_CONTENT, "XmpText", 'type="Bag"'),
        (_IPTC_CONTENT + "[1]", "XmpText", 'type="Struct"'),
        (_IPTC_CONTENT + "[1]/xmp:Identifier", "XmpBag",
         [_REGION_TYPE_URN + region_type]),
        (_IPTC_CONTENT + "[1]/iptcExt:Name", "LangAlt",
         _IPTC_LANGUAGE + region_type)]
    if _IPTC_TYPES[region_type]:
        fields += [
            (_IPTC_CONTENT + "[2]", "XmpText", 'type="Struct"'),
            (_IPTC_CONTENT + "[2]/xmp:Identifier", "XmpBag",
             [_IPTC_TYPES[region_type]])]
    return fields


def _region_from_iptc(fields, size):
    """Build a region from an item of the IPTC list.

    Args:
        fields (dict): The fields (see _xmp_fields).
        size (tuple[int, int] | None): The size of the stored image.

    Returns:
        dict | None: The region, as in _region_from_fields, or None when it
        is not one of Bagheera.
    """
    region_type = next((
        name for suffix, (_type, value) in fields.items()
        if suffix.startswith(_IPTC_CONTENT + "[")
        and suffix.endswith("/xmp:Identifier") and isinstance(value, list)
        for name in _IPTC_TYPES if _REGION_TYPE_URN + name in value), None)
    values = {suffix[len(_IPTC_BOUNDARY + "/iptcExt:"):]: value
              for suffix, (_type, value) in fields.items()
              if suffix.startswith(_IPTC_BOUNDARY + "/iptcExt:")}
    if region_type is None or values.get("rbShape") != "rectangle":
        return None
    try:
        x, y, w, h = (float(values[f"rb{side}"]) for side in "XYWH")
    except (KeyError, ValueError):
        return None
    if values.get("rbUnit") == "pixel":
        if not size:
            return None
        x, y, w, h = x / size[0], y / size[1], w / size[0], h / size[1]
    region = {}
    if _IPTC_NAME in fields:
        # Only the first language: Bagheera writes one.
        region['name'] = re.split(
            r', (?=lang=")', fields[_IPTC_NAME][1])[0].removeprefix(_IPTC_LANGUAGE)
    region.update(x=round(x + w / 2, _CENTER_DECIMALS),
                  y=round(y + h / 2, _CENTER_DECIMALS), w=w, h=h, type=region_type)
    content = {suffix: value for suffix, value in fields.items()
               if suffix.startswith(_IPTC_CONTENT)}
    extra = [(suffix, *value) for suffix, value in fields.items()
             if suffix not in ("", _IPTC_NAME) and suffix not in content
             and not suffix.startswith(_IPTC_BOUNDARY)]
    if content != {suffix: tuple(value)
                   for suffix, *value in _content_type(region_type)}:
        # Another program added something to the type.
        extra += [(suffix, *value) for suffix, value in content.items()]
    if extra:
        region['extra'] = extra
    return region


def _iptc_regions(image):
    """Return the IPTC regions of an image.

    Returns:
        tuple[list[dict], list[dict]]: Those of Bagheera, relative to the
        stored image, and the fields of the others.
    """
    size = _image_size(image)
    regions, others = [], []
    for fields in _xmp_fields(image.xmpData(), _IPTC_LIST_KEY).values():
        region = _region_from_iptc(fields, size)
        if region is None:
            others.append(fields)
        else:
            regions.append(region)
    return regions, others


def _write_iptc_regions(xmp, regions, others):
    """Replace the list of IPTC regions.

    Args:
        xmp (exiv2.XmpData): The XMP data of the image.
        regions (list[dict]): The regions of Bagheera.
        others (list[dict]): The fields of the regions of other programs.
    """
    _erase_xmp(xmp, _IPTC_LIST_KEY)
    items = [[(suffix, *value) for suffix, value in fields.items() if suffix]
             for fields in others]
    for region in regions:
        region_type = normalize_region_type(region['type'])
        x, y, w, h = _box(region)
        fields = [(f"{_IPTC_BOUNDARY}/iptcExt:{name}", "XmpText", value)
                  for name, value in (
                      ("rbShape", "rectangle"), ("rbUnit", "relative"),
                      ("rbX", str(round(x - w / 2, _CORNER_DECIMALS))),
                      ("rbY", str(round(y - h / 2, _CORNER_DECIMALS))),
                      ("rbW", str(w)), ("rbH", str(h)))]
        if region.get('name') is not None:
            fields.append((_IPTC_NAME, "LangAlt",
                           _IPTC_LANGUAGE + str(region['name'])))
        extra = list(region.get('extra', ()))
        if not any(_REGION_TYPE_URN + region_type in value
                   for _suffix, _type, value in extra if isinstance(value, list)):
            extra = [field for field in extra
                     if not field[0].startswith(_IPTC_CONTENT)]
            fields += _content_type(region_type)
        items.append(fields + extra)
    if items:
        xmp[_IPTC_LIST_KEY] = exiv2.XmpTextValue('type="Bag"')
    for i, fields in enumerate(items, 1):
        _write_fields(xmp, f"{_IPTC_LIST_KEY}[{i}]", fields)


def _has_types_out_of_standard(xmp):
    """True if there are MWG regions that Bagheera writes as IPTC ones."""
    return any(
        "/mwg-rs:Type" in fields and not _is_circle(fields)
        and _is_iptc_type(fields["/mwg-rs:Type"][1])
        for fields in _xmp_fields(xmp, _REGION_LIST_KEY).values())


def _mp_box(fields):
    """Return the box of a region of Microsoft as an MWG one, or None."""
    _type, rectangle = fields.get(_MP_RECTANGLE, (None, ""))
    try:
        left, top, width, height = map(float, rectangle.split(","))
    except ValueError:
        return None
    return left + width / 2, top + height / 2, width, height


def _box(region):
    return tuple(region[side] for side in "xywh")


def _same_box(one, other):
    return all(abs(a - b) < _SAME_BOX for a, b in zip(one, other))


def _in_boxes(region, boxes):
    return any(_same_box(_box(region), box) for box in boxes)


def _follows_standard(xmp, mp_boxes):
    """Tell which regions of a file are relative to the stored image.

    Up to version 2.1, Bagheera wrote them relative to the image shown. The
    files that it writes now have a mark. In the others, digiKam also wrote
    the regions that are the same in its copy, and Bagheera never changed
    that copy. Without a copy, the size of the image is only noted by the
    programs that follow the standard.

    Args:
        xmp (Iterable): The XMP data of the image.
        mp_boxes (list[tuple]): The boxes of the copy of digiKam.

    Returns:
        Callable[[dict], bool]: Tells it for a region as it is in the file.
    """
    if _xmp_text(xmp, _FRAME_KEY) == _STORED_FRAME or (
            not mp_boxes and _applied_dimensions(xmp) is not None):
        return lambda _region: True
    return lambda region: _in_boxes(region, mp_boxes)


def _mp_boxes(xmp):
    boxes = (_mp_box(fields)
             for fields in _xmp_fields(xmp, _MP_LIST_KEY).values())
    return [box for box in boxes if box is not None]


def _stored_regions(image, path):
    """Return the regions of an image relative to the stored image.

    Args:
        image (exiv2.Image): The image.
        path (str): Its path.

    Returns:
        tuple[list, list, list]: The regions, the fields of the MWG ones
        that Bagheera cannot show (circles, points and incomplete regions),
        and the positions of the incomplete ones.
    """
    xmp = image.xmpData()
    size = _applied_dimensions(xmp) or _image_size(image)
    regions, others, incomplete = [], [], []
    for position, fields in _xmp_fields(xmp, _REGION_LIST_KEY).items():
        region = None if _is_circle(fields) else _region_from_fields(fields, size)
        if region is not None:
            regions.append(region)
            continue
        others.append(fields)
        if not _is_circle(fields):
            incomplete.append(position)
    orientation = _shown_orientation(image, path)
    if orientation != 1 and regions:
        follows_standard = _follows_standard(xmp, _mp_boxes(xmp))
        regions = [region if follows_standard(region)
                   else stored_region(region, orientation)
                   for region in regions]
    return regions + _iptc_regions(image)[0], others, incomplete


def _write_fields(xmp, key, fields):
    """Write the fields of an item of an XMP list (see _xmp_fields)."""
    for suffix, type_name, value in fields:
        xmp[key + suffix] = _xmp_value(type_name, value)


def _copied_faces(mp_items, previous, regions, replace):
    """Return the items that the copy of Microsoft must have now.

    Args:
        mp_items (list[dict]): The fields of the current items.
        previous (list[dict]): The regions that the file had.
        regions (list[dict]): The ones it has now. Both are relative to the
            stored image.
        replace (bool): Drop the items that are not the copy of a region.

    Returns:
        list[list[tuple]]: The fields of each item.
    """
    boxes = [_mp_box(fields) for fields in mp_items]
    names = [fields.get(_MP_NAME, (None, ""))[1] for fields in mp_items]
    faces = [region for region in regions if normalize_region_type(
        region.get('type')) == DEFAULT_REGION_TYPE]
    used = set()
    copies = []
    for face in faces:
        name = str(face.get('name') or "")
        item = next((i for i, box in enumerate(boxes) if i not in used
                     and box is not None and _same_box(_box(face), box)), None)
        if item is None and name:
            item = next((i for i, other in enumerate(names)
                         if i not in used and other == name), None)
        other_fields = []
        if item is not None:
            used.add(item)
            other_fields = [
                (suffix, *value) for suffix, value in mp_items[item].items()
                if suffix not in ("", _MP_RECTANGLE, _MP_NAME)]
        x, y, w, h = _box(face)
        rectangle = ", ".join(f"{value:.6g}" for value in (
            x - w / 2, y - h / 2, w, h))
        copies.append([
            (_MP_RECTANGLE, "XmpText", rectangle),
            *([(_MP_NAME, "XmpText", name)] if name else []), *other_fields])
    # Another program may have noted faces that are not among the regions,
    # or people without a place in the image.
    known_boxes = [_box(region) for region in [*previous, *regions]]
    known_names = {region.get('name') for region in [*previous, *regions]}
    for i, fields in enumerate(mp_items):
        if i in used:
            continue
        if boxes[i] is not None and (
                replace or names[i] in known_names
                or any(_same_box(boxes[i], box) for box in known_boxes)):
            continue
        copies.append([(suffix, *value) for suffix, value in fields.items()
                       if suffix])
    return copies


class XmpManager:
    """
    A static class that provides methods to read and write regions data
    to and from XMP metadata in image files.
    """

    @staticmethod
    def load_regions(path, strict=False):
        """
        Loads regions data from a file's XMP metadata.

        This method reads the MWG regions and then the IPTC ones of Bagheera
        (bodies, objects and landmarks), and returns them as a list of
        dictionaries.
        Each dictionary contains the region's name and its normalized coordinates
        (center x, center y, width, height), relative to the image as it is
        shown. What Bagheera does not use of a region (its description, the
        extensions of other programs...) is in ``extra``, so that it is
        written again with the region. The circles and the points are left
        out, and write_regions keeps them.

        Args:
            path (str): The path to the image file.
            strict (bool): Raise on read errors instead of returning an empty list.

        Returns:
            list: A list of dictionaries, where each dictionary represents a region.
                  Returns an empty list if exiv2 is not available or on error.
        """
        if strict and (not exiv2 or not path or not os.path.exists(path)):
            raise IOError(f"Cannot read regions from {path}: exiv2 or image unavailable")
        if not exiv2 or not path or not os.path.exists(path):
            return []

        try:
            image = open_metadata(path, exiv2, need_xmp=True)
            regions, _others, incomplete = _stored_regions(image, path)
            if strict and incomplete:
                raise ValueError(
                    f"Incomplete XMP region {incomplete[0]} in {path}")
            orientation = _shown_orientation(image, path)
            return [shown_region(region, orientation) for region in regions]
        except Exception as e:
            if strict:
                raise
            logger.info("Could not read the regions of %s: %s", path, e)
        return []

    @staticmethod
    def write_regions(path, regions, replace_copy=False):
        """
        Replaces the regions of a file, without any other precaution.

        The bodies, objects and landmarks are written as IPTC regions, and
        the others as MWG ones.

        For copies that still have to replace the original file: nobody is
        told (see notify_regions_saved) and the modification time changes.
        Use save_regions for the files of the user.

        The size of the image is noted with the regions, as the standard
        asks. If the file has a copy of the faces in the format of
        Microsoft, it follows the regions.

        Args:
            path (str): The path to the image file.
            regions (list): A list of region dictionaries to save, relative
                to the image as it is shown.
            replace_copy (bool): Drop from the copy of Microsoft the faces
                that are not among the regions, instead of keeping those
                that Bagheera did not know.
        """
        image = open_metadata(path, exiv2, need_xmp=True)
        xmp = image.xmpData()
        previous, others, _incomplete = _stored_regions(image, path)
        size = _image_size(image) or _applied_dimensions(xmp)
        orientation = _shown_orientation(image, path)
        regions = [stored_region(region, orientation) for region in regions or ()]
        mp_items = list(_xmp_fields(xmp, _MP_LIST_KEY).values())

        previous_iptc, other_iptc = _iptc_regions(image)
        iptc = [region for region in regions if _is_iptc_type(region.get('type'))]
        if iptc or previous_iptc:
            _write_iptc_regions(xmp, iptc, other_iptc)
        mwg = [region for region in regions
               if not _is_iptc_type(region.get('type'))]

        _erase_xmp(xmp, _REGIONS_KEY, _FRAME_KEY)
        if mwg or others:
            xmp[_FRAME_KEY] = _STORED_FRAME
            if size:
                xmp[_DIMENSIONS_KEY] = exiv2.XmpTextValue('type="Struct"')
                for name, value in (("w", str(size[0])), ("h", str(size[1])),
                                    ("unit", "pixel")):
                    xmp[f"{_DIMENSIONS_KEY}/stDim:{name}"] = value
            # An array must exist before its items: without it, the XMP
            # toolkit fails with "Indexing applied to non-array".
            xmp[_REGION_LIST_KEY] = exiv2.XmpTextValue('type="Bag"')

        # The index for XMP arrays is 1-based.
        for i, region in enumerate(mwg, 1):
            base = f"{_REGION_LIST_KEY}[{i}]"
            # A region without a name (MWG allows it) is written without
            # one, so it reads back as the region given to the listeners of
            # notify_regions_saved. The same goes for the type.
            if region.get('name') is not None:
                xmp[f"{base}/mwg-rs:Name"] = str(region['name'])
            if region.get('type') is not None:
                xmp[f"{base}/mwg-rs:Type"] = str(region['type'])
            for side in "xywh":
                xmp[f"{base}{_AREA}/stArea:{side}"] = str(region[side])
            xmp[f"{base}{_AREA}/stArea:unit"] = 'normalized'
            _write_fields(xmp, base, [
                field for field in region.get('extra', ())
                if not field[0].startswith("/iptcExt:")])
        for i, fields in enumerate(others, len(mwg) + 1):
            _write_fields(xmp, f"{_REGION_LIST_KEY}[{i}]",
                          [(suffix, *value) for suffix, value in fields.items()
                           if suffix not in ("", _AREA)])

        if mp_items:
            copies = _copied_faces(mp_items, previous, regions, replace_copy)
            _erase_xmp(xmp, _MP_LIST_KEY if copies else _MP_KEY)
            if copies:
                xmp[_MP_LIST_KEY] = exiv2.XmpTextValue('type="Bag"')
            for i, fields in enumerate(copies, 1):
                _write_fields(xmp, f"{_MP_LIST_KEY}[{i}]", fields)

        save_metadata(image)

    @staticmethod
    def save_regions(path, regions):
        """
        Saves a list of regions to a file's XMP metadata.

        This method performs a clean write by first removing all existing
        region metadata from the file and then writing the new data.
        This method preserves the file's original modification time.

        Args:
            path (str): The path to the image file.
            regions (list): A list of region dictionaries to save.

        Returns:
            bool: True on success, False on failure.
        """
        if not exiv2 or not path:
            return False
        try:
            with _staged_metadata_write(path, exiv2) as temporary:
                XmpManager.write_regions(temporary, regions)

            warn_without_baloo()
            mark_app_modified(path)
            notify_regions_saved(path, _in_file_order(regions))
            return True
        except Exception as e:
            if _is_jpeg_segment_too_large(e):
                msg = i18nc(
                    "@info",
                    "Metadata size limit exceeded for '%1'. This JPEG file has too much existing metadata (XMP) to save more.",
                    os.path.basename(path))
                logger.error(msg)
                raise IOError(msg) from e
            logger.error(f"Error saving regions to XMP: {e}")
            raise
