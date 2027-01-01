"""
Region utilities for Bagheera.

Pure helpers shared by the image viewer and the region browser to work with
the MWG regions stored in the XMP data of the images. Nothing here touches
widgets, so the logic can be tested without a GUI.

A region is identified by its file and its geometry, never by its name: the
name is only an attribute. The region thumbnails are cached under a key built
from the geometry, so renaming a region never regenerates its thumbnail.

The XMP data stores the short name of a region (the last level of its tag).
Its full tag is resolved against the tags of the file each time it is needed,
so renaming a parent tag (which only changes the file tags) is reflected
without reading the XMP data again.

Classes:
    Region: One region of a file, as read from its XMP data.
    FileRegions: The regions of one file plus its identity and stamp.
    RegionSelection: What the region browser shows (a type, a tag or the
        unnamed regions of a type).

Functions:
    normalize_region_type: Canonical spelling of an MWG region type.
    clamp_region_geometry: Validate and clamp a normalized region box.
    region_geom_key: Stable key of a region geometry.
    transform_region: A region after rotating or flipping its image.
    shown_region: A region of the stored image, in the image as it is shown.
    stored_region: The opposite of shown_region.
    file_cache_key: LMDB key of a file identity.
    regions_from_dicts: Build Region objects from XMP region dictionaries.
    region_type_roots: Root tags configured for a region type.
    region_type_for_tag: Region type whose roots own a tag.
    resolve_region_tag: Full tag of a region from its short name.
    resolved_region_tags: Resolved tags of the regions of a file, cached.
    region_tag_tree: Region counts per type and tag for the region browser.
    oriented_pil_image: Apply the EXIF orientation to a Pillow image.

Region coordinates are relative to the image as the viewer shows it, that is
with its EXIF orientation applied. Everything that detects or crops regions
must work on the oriented pixels. In the files they are relative to the stored
image, before the orientation, as the MWG standard says: XmpManager converts
them when it reads and writes them.
"""
import hashlib
import json
import logging
import math
import struct
from dataclasses import dataclass, field, replace

from .constants import (
    APP_CONFIG, DEFAULT_REGION_TYPE, REGION_ROOT_TAG_KEYS, REGION_TYPE_TAG_KEYS,
    get_region_roots)
from .i18n import i18nc

logger = logging.getLogger(__name__)

# EXIF tag holding the image orientation.
_EXIF_ORIENTATION = 0x0112

# Decimals kept from the normalized coordinates when building geometry
# keys: enough to tell regions apart, and stable against the rounding of
# the text representation written to the XMP data.
REGION_GEOMETRY_DECIMALS = 5

# Decimals kept when a region is converted between the stored image and the
# image shown. They only remove the noise of the floating point.
_CONVERTED_DECIMALS = 12

# Where the center of a region goes when each EXIF orientation is applied.
_SHOWN_CENTERS = {
    2: lambda x, y: (1 - x, y),
    3: lambda x, y: (1 - x, 1 - y),
    4: lambda x, y: (x, 1 - y),
    5: lambda x, y: (y, x),
    6: lambda x, y: (1 - y, x),
    7: lambda x, y: (1 - y, 1 - x),
    8: lambda x, y: (y, 1 - x),
}

# The orientation that undoes each one, when it is not itself.
_OPPOSITE_ORIENTATIONS = {6: 8, 8: 6}

_TYPES_BY_LOWER = {name.lower(): name for name in REGION_TYPE_TAG_KEYS}


def normalize_region_type(value):
    """Return the canonical spelling of an MWG region type.

    Known types ("Face", "Pet", ...) are matched ignoring case; an empty
    value is the default type. Unknown types are returned unchanged.

    Args:
        value (str | None): The type read from the XMP data.

    Returns:
        str: The canonical region type.
    """
    if not value:
        return DEFAULT_REGION_TYPE
    text = str(value).strip()
    return _TYPES_BY_LOWER.get(text.lower(), text or DEFAULT_REGION_TYPE)


def region_type_label(region_type):
    """Return the translated name of a region type such as "Face" or "Pet"."""
    labels = {
        "face": i18nc("@item:intext region type", "Face"),
        "pet": i18nc("@item:intext region type", "Pet"),
        "body": i18nc("@item:intext region type", "Body"),
        "object": i18nc("@item:intext region type", "Object"),
        "landmark": i18nc("@item:intext region type", "Landmark"),
    }
    return labels.get(str(region_type).lower(), str(region_type))


def clamp_region_geometry(x, y, w, h):
    """Validate a normalized region box and clamp it into the image.

    The box is given by its center (``x``, ``y``) and size (``w``, ``h``),
    all relative to the image size. The size is limited to 1.0 and the
    center moved so the whole box lies inside the image, as the viewer
    does when it loads regions.

    Args:
        x (float): Center x.
        y (float): Center y.
        w (float): Width.
        h (float): Height.

    Returns:
        tuple[float, float, float, float] | None: The clamped box, or
        ``None`` when a value is not a finite number or the size is not
        positive.
    """
    try:
        x, y, w, h = float(x), float(y), float(w), float(h)
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(value) for value in (x, y, w, h)):
        return None
    if w <= 0 or h <= 0:
        return None
    w = min(w, 1.0)
    h = min(h, 1.0)
    x = max(w / 2.0, min(x, 1.0 - w / 2.0))
    y = max(h / 2.0, min(y, 1.0 - h / 2.0))
    return x, y, w, h


def region_geom_key(x, y, w, h):
    """Return a stable key identifying a region geometry.

    Args:
        x (float): Center x (normalized and clamped).
        y (float): Center y.
        w (float): Width.
        h (float): Height.

    Returns:
        str: 16 hexadecimal characters.
    """
    text = ",".join(f"{value:.{REGION_GEOMETRY_DECIMALS}f}" for value in (x, y, w, h))
    return hashlib.blake2b(text.encode("ascii"), digest_size=8).hexdigest()


def transform_region(region, transform):
    """Return a region after rotating or flipping its image.

    Args:
        region (dict): The region, with normalized ``x``, ``y`` (its
            center), ``w`` and ``h``.
        transform (QTransform): A flip or a rotation by a multiple of 90
            degrees, which are the ones that keep the regions rectangular.

    Returns:
        dict: A copy of the region with its new position and size.
    """
    from_left = region['x'] - 0.5
    from_top = region['y'] - 0.5
    return {
        **region,
        'x': 0.5 + transform.m11() * from_left + transform.m21() * from_top,
        'y': 0.5 + transform.m12() * from_left + transform.m22() * from_top,
        'w': (abs(transform.m11()) * region['w']
              + abs(transform.m21()) * region['h']),
        'h': (abs(transform.m12()) * region['w']
              + abs(transform.m22()) * region['h']),
    }


def shown_region(region, orientation):
    """Return a region of the stored image as it is in the image shown.

    Args:
        region (dict): The region, with normalized ``x``, ``y`` (its
            center), ``w`` and ``h``.
        orientation (int): EXIF orientation of the image, from 1 to 8.

    Returns:
        dict: A copy of the region with its new position and size.
    """
    region = dict(region)
    shown_center = _SHOWN_CENTERS.get(orientation)
    if shown_center is None:
        return region
    x, y = shown_center(region['x'], region['y'])
    w, h = region['w'], region['h']
    if orientation >= 5:
        w, h = h, w
    region.update((key, round(value, _CONVERTED_DECIMALS))
                  for key, value in zip("xywh", (x, y, w, h)))
    return region


def stored_region(region, orientation):
    """Return a region of the image shown as it is in the stored image.

    Args:
        region (dict): The region (see shown_region).
        orientation (int): EXIF orientation of the image, from 1 to 8.

    Returns:
        dict: A copy of the region with its new position and size.
    """
    return shown_region(
        region, _OPPOSITE_ORIENTATIONS.get(orientation, orientation))


def file_cache_key(dev, inode):
    """Return the LMDB key of a file identity, as the metadata cache does.

    Args:
        dev (int): Device id (``st_dev``).
        inode (int | bytes): Inode number, or its packed 8-byte form.

    Returns:
        str: ``"<dev>-<inode hex>"``.
    """
    inode_key = struct.pack('Q', inode) if isinstance(inode, int) else inode
    return f"{dev}-{inode_key.hex()}"


@dataclass(frozen=True, slots=True)
class Region:
    """One region of a file, as stored in its XMP data.

    Attributes:
        index (int): Position in the file's region list.
        type (str): Canonical region type ("Face", "Pet", ...).
        name (str): Short name stored in the XMP data ("" when missing).
        x (float): Center x, normalized and clamped.
        y (float): Center y.
        w (float): Width.
        h (float): Height.
        geom (str): Geometry key (see region_geom_key).
    """
    index: int
    type: str
    name: str
    x: float
    y: float
    w: float
    h: float
    geom: str

    def as_dict(self, name=None):
        """Return the region as the dictionary used by the viewer.

        Args:
            name (str | None): Name to store instead of the short name
                (e.g. the resolved full tag).

        Returns:
            dict: Keys ``name``, ``type``, ``x``, ``y``, ``w`` and ``h``.
        """
        return {
            'name': self.name if name is None else name,
            'type': self.type,
            'x': self.x, 'y': self.y, 'w': self.w, 'h': self.h,
        }


@dataclass(frozen=True, slots=True)
class FileRegions:
    """The regions of one file.

    Attributes:
        path (str): Absolute file path.
        dev (int): Device id.
        inode (int): Inode number.
        stamp (float): ``st_ctime`` of the file when the regions were read.
            Writing the XMP data keeps ``st_mtime`` but changes ``st_ctime``.
        regions (tuple[Region, ...]): The valid regions of the file.
        mtime (float): ``st_mtime`` of the file when the regions were read.
        tags (tuple[str, ...] | None): Tags of the file when the regions
            were read, or ``None`` when they were not read (files without
            regions). They are used for files outside the current set.
        rating (int): Rating of the file when its tags were read.
    """
    path: str
    dev: int
    inode: int
    stamp: float
    regions: tuple = field(default_factory=tuple)
    mtime: float = 0.0
    tags: tuple | None = None
    rating: int = 0

    @property
    def file_key(self):
        """Return the LMDB key of the file identity."""
        return file_cache_key(self.dev, self.inode)

    def with_path(self, path):
        """Return a copy that refers to another path (the file was moved)."""
        return replace(self, path=path)

    def item_data(self):
        """Return ``(mtime, tags, rating)``, or None without known tags."""
        if self.tags is None:
            return None
        return self.mtime, list(self.tags), self.rating


def regions_from_dicts(region_dicts):
    """Build Region objects from region dictionaries.

    Invalid boxes are skipped and repeated regions (same geometry and name)
    are kept once, as the viewer does when it loads them.

    Args:
        region_dicts (Iterable[dict]): Dictionaries with ``x``, ``y``,
            ``w``, ``h`` and optionally ``name`` and ``type``, such as those
            returned by ``XmpManager.load_regions``.

    Returns:
        tuple[Region, ...]: The regions, in their original order.
    """
    regions = []
    seen = set()
    for index, data in enumerate(region_dicts or ()):
        if not isinstance(data, dict):
            continue
        box = clamp_region_geometry(
            data.get('x'), data.get('y'), data.get('w'), data.get('h'))
        if box is None:
            continue
        name = str(data.get('name') or "").strip()
        geom = region_geom_key(*box)
        signature = (geom, name)
        if signature in seen:
            continue
        seen.add(signature)
        regions.append(Region(index, normalize_region_type(data.get('type')),
                              name, *box, geom))
    return tuple(regions)


def regions_to_json(regions):
    """Serialize regions for the LMDB region index.

    Args:
        regions (Iterable[Region]): The regions of a file.

    Returns:
        bytes: UTF-8 JSON.
    """
    payload = [[r.index, r.type, r.name, r.x, r.y, r.w, r.h] for r in regions]
    return json.dumps(payload, separators=(",", ":")).encode("utf-8")


def regions_from_json(data):
    """Deserialize regions stored by regions_to_json.

    Args:
        data (bytes): UTF-8 JSON.

    Returns:
        tuple[Region, ...]: The regions.

    Raises:
        ValueError: The data is not a valid region list.
    """
    try:
        payload = json.loads(bytes(data).decode("utf-8"))
        regions = []
        for index, rtype, name, x, y, w, h in payload:
            box = clamp_region_geometry(x, y, w, h)
            if box is None:
                continue
            regions.append(Region(int(index), normalize_region_type(rtype),
                                  str(name), *box, region_geom_key(*box)))
        return tuple(regions)
    except (TypeError, ValueError, UnicodeDecodeError) as exc:
        raise ValueError(f"Invalid region data: {exc}") from exc


def region_type_roots(region_type, config=None):
    """Return the root tags configured for a region type.

    Args:
        region_type (str): Canonical region type.
        config (dict | None): Configuration to read (APP_CONFIG by default).

    Returns:
        list[str]: The roots; empty for unknown types.
    """
    config_key = REGION_TYPE_TAG_KEYS.get(normalize_region_type(region_type))
    if config_key is None:
        return []
    return get_region_roots(config_key, config)


def _tag_under(tag, root):
    return tag == root or tag.startswith(root + "/")


def region_type_for_tag(tag, config=None):
    """Return the region type whose root tags own a tag.

    Args:
        tag (str): A full tag such as ``Person/Family/John``.
        config (dict | None): Configuration to read (APP_CONFIG by default).

    Returns:
        str | None: The region type, or ``None`` when no type owns the tag.
    """
    if not tag:
        return None
    for region_type in REGION_TYPE_TAG_KEYS:
        if any(_tag_under(tag, root)
               for root in region_type_roots(region_type, config)):
            return region_type
    return None


def resolve_region_tag(name, region_type, file_tags, config=None):
    """Return the full tag of a region from its short name.

    The XMP data stores the last level of the tag; the full tag is the tag
    of the file whose last level matches it. When several tags match, the
    ones below the roots configured for the region type are preferred, so a
    face named "Joe" resolves to ``Person/Joe`` rather than ``Friends/Joe``.

    Args:
        name (str): The name stored in the XMP data. A name with slashes is
            taken as a full tag when the file has that tag.
        region_type (str): The region type.
        file_tags (Iterable[str]): The tags of the file.
        config (dict | None): Configuration to read (APP_CONFIG by default).

    Returns:
        str | None: The full tag, or ``None`` when no tag of the file
        matches (the region is then considered unnamed).
    """
    if not name or not file_tags:
        return None
    tags = list(file_tags)
    if "/" in name and name in tags:
        return name
    short_name = name.rsplit("/", 1)[-1]
    candidates = [tag for tag in tags if tag.rsplit("/", 1)[-1] == short_name]
    if not candidates:
        return None
    roots = region_type_roots(region_type, config)
    preferred = [tag for tag in candidates
                 if any(_tag_under(tag, root) for root in roots)]
    return (preferred or candidates)[0]


def region_display_name(region, tag):
    """Return the text shown for a region: its tag's last level or its name.

    Args:
        region (Region): The region.
        tag (str | None): Its resolved full tag.

    Returns:
        str: The name, or an empty string for a region without name.
    """
    if tag:
        return tag.rsplit("/", 1)[-1]
    return region.name.rsplit("/", 1)[-1] if region.name else ""


@dataclass(frozen=True, slots=True)
class RegionSelection:
    """What the region browser shows.

    Attributes:
        region_type (str): Canonical region type.
        tag (str | None): Tag whose regions (including those of the tags
            below it) are shown; ``None`` shows every region of the type.
        unnamed (bool): Show only the regions of the type without a
            resolved tag.
    """
    region_type: str
    tag: str | None = None
    unnamed: bool = False

    def matches(self, region_type, tag):
        """Return whether a region of a type and resolved tag is shown.

        Args:
            region_type (str): The region type.
            tag (str | None): The resolved full tag of the region.

        Returns:
            bool: Whether the region belongs to the selection.
        """
        if region_type != self.region_type:
            return False
        if self.unnamed:
            return tag is None
        if self.tag is None:
            return True
        return tag is not None and _tag_under(tag, self.tag)

    @property
    def node_id(self):
        """Return a hashable id of the tree node for this selection."""
        if self.unnamed:
            return (self.region_type, None, True)
        return (self.region_type, self.tag, False)


# Key of the region root settings in the caches of resolved_region_tags.
_ROOTS_KEY = object()


def resolved_region_tags(path, file_regions, tags, cache=None, config=None):
    """Return the resolved tag of each region of a file.

    Args:
        path (str): The file.
        file_regions (FileRegions): Its indexed regions.
        tags (Iterable[str] | None): Its tags.
        cache (dict | None): Results of previous calls by path, reused
            while the file keeps the same FileRegions object and tags. It
            is emptied when the region root tags change.
        config (dict | None): Configuration to read (APP_CONFIG by default).

    Returns:
        tuple[tuple[str, str | None], ...]: ``(type, tag)`` of each region,
        in the order of ``file_regions.regions``.
    """
    tags_key = tuple(tags or ())
    if cache is not None:
        # The roots decide between tags with the same last level.
        roots = tuple(map((APP_CONFIG if config is None else config).get,
                          REGION_ROOT_TAG_KEYS))
        if cache.get(_ROOTS_KEY) != roots:
            cache.clear()
            cache[_ROOTS_KEY] = roots
    entry = cache.get(path) if cache is not None else None
    if entry is not None and entry[0] is file_regions and \
            entry[1] == tags_key:
        return entry[2]
    resolved = tuple(
        (region.type, resolve_region_tag(region.name, region.type, tags_key,
                                         config))
        for region in file_regions.regions)
    if cache is not None:
        cache[path] = (file_regions, tags_key, resolved)
    return resolved


def region_tag_tree(items, regions_provider, config=None, cache=None):
    """Count the regions of a set of files per type and tag.

    Args:
        items (Iterable[tuple[str, Iterable[str]]]): ``(path, tags)`` of the
            files in scope.
        regions_provider (Callable[[str], FileRegions | None]): Returns the
            indexed regions of a path (``None`` when not read yet).
        config (dict | None): Configuration to read (APP_CONFIG by default).
        cache (dict | None): Resolved tags of each file from a previous
            call, reused while the file keeps the same FileRegions object
            and tags (refreshing the tree of a large library then only
            resolves the files that changed). It must be cleared when the
            region root tags change.

    Returns:
        dict[str, dict]: For each region type with regions, a dictionary
        with ``total`` (int), ``unnamed`` (int) and ``tags`` (a dict mapping
        every full tag, and every level above it, to the number of regions
        at or below it).
    """
    tree = {}
    for path, tags in items:
        file_regions = regions_provider(path)
        if not file_regions or not file_regions.regions:
            continue
        resolved = resolved_region_tags(path, file_regions, tags, cache,
                                        config)
        for region_type, tag in resolved:
            node = tree.get(region_type)
            if node is None:
                node = tree[region_type] = {"total": 0, "unnamed": 0,
                                            "leaves": {}}
            node["total"] += 1
            if tag is None:
                node["unnamed"] += 1
            else:
                node["leaves"][tag] = node["leaves"].get(tag, 0) + 1
    # Every level of a tag counts the regions at or below it; it is
    # computed once per distinct tag rather than once per region.
    for node in tree.values():
        counts = {}
        for tag, count in node.pop("leaves").items():
            levels = tag.split("/")
            for depth in range(1, len(levels) + 1):
                prefix = "/".join(levels[:depth])
                counts[prefix] = counts.get(prefix, 0) + count
        node["tags"] = counts
    return tree


def oriented_pil_image(image):
    """Return a Pillow image with its EXIF orientation applied.

    The viewer and the region thumbnails decode images with their EXIF
    orientation applied, and region coordinates are relative to that
    oriented image. Detections and crops made with Pillow, which keeps the
    stored pixels, must apply it too or they miss the region in rotated
    images (portrait photos from cameras and phones).

    Args:
        image (PIL.Image.Image): An open image.

    Returns:
        PIL.Image.Image: A transposed copy, or ``image`` itself when there
        is no orientation to apply or its EXIF data cannot be read.
    """
    try:
        orientation = image.getexif().get(_EXIF_ORIENTATION)
    except Exception as exc:  # Broken EXIF data: keep the stored pixels.
        logger.debug("Could not read the EXIF orientation: %s", exc)
        return image
    if orientation not in (2, 3, 4, 5, 6, 7, 8):
        return image
    from PIL import ImageOps
    try:
        return ImageOps.exif_transpose(image)
    except Exception as exc:
        logger.warning("Could not apply the EXIF orientation: %s", exc)
        return image
