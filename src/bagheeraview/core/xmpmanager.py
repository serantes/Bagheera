"""
XMP Manager Module for Bagheera.

This module provides a dedicated class for handling XMP metadata, specifically
for reading and writing regions information compliant with the Metadata
Working Group (MWG) standard. It relies on the `exiv2` library for all
metadata operations.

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
from .metadatamanager import (
    warn_without_baloo, mark_app_modified, _is_jpeg_segment_too_large,
    _staged_metadata_write)
from .i18n import i18nc
try:
    import exiv2
except ImportError:
    exiv2 = None

logger = logging.getLogger(__name__)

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


class XmpManager:
    """
    A static class that provides methods to read and write regions data
    to and from XMP metadata in image files.
    """

    @staticmethod
    def load_regions(path, strict=False):
        """
        Loads regions data from a file's XMP metadata (MWG Regions).

        This method parses the XMP data structure for a `mwg-rs:RegionList`,
        extracts all regions, and returns them as a list of dictionaries.
        Each dictionary contains the region's name and its normalized coordinates
        (center x, center y, width, height).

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

        regions = []
        try:
            img = exiv2.ImageFactory.open(path)
            # readMetadata() is crucial to populate the data structures.
            img.readMetadata()
            xmp = img.xmpData()

            regions_list = {}
            for datum in xmp:
                key = datum.key()
                if "mwg-rs:RegionList" in key:
                    # Use regex to find the index of the region in the list,
                    # e.g., RegionList[1], RegionList[2], etc.
                    m = re.search(r'RegionList\[(\d+)\]', key)
                    if m:
                        idx = int(m.group(1))
                        if idx not in regions_list:
                            regions_list[idx] = {}
                        val = datum.toString()
                        if key.endswith("/mwg-rs:Name"):
                            regions_list[idx]['name'] = val
                        elif key.endswith("/stArea:x"):
                            regions_list[idx]['x'] = float(val)
                        elif key.endswith("/stArea:y"):
                            regions_list[idx]['y'] = float(val)
                        elif key.endswith("/stArea:w"):
                            regions_list[idx]['w'] = float(val)
                        elif key.endswith("/stArea:h"):
                            regions_list[idx]['h'] = float(val)
                        elif key.endswith("/mwg-rs:Type"):
                            regions_list[idx]['type'] = val

            # Convert the structured dictionary into a flat list of regions,
            # preserving all regions (including 'Pet', etc.) to avoid data loss.
            for idx, data in sorted(regions_list.items()):
                if 'x' in data and 'y' in data and 'w' in data and 'h' in data:
                    regions.append(data)
                elif strict:
                    raise ValueError(f"Incomplete XMP region {idx} in {path}")
        except Exception as e:
            if strict:
                raise
            logger.info("Could not read the regions of %s: %s", path, e)
        return regions

    @staticmethod
    def write_regions(path, regions):
        """
        Replaces the MWG Regions of a file, without any other precaution.

        For copies that still have to replace the original file: nobody is
        told (see notify_regions_saved) and the modification time changes.
        Use save_regions for the files of the user.

        Args:
            path (str): The path to the image file.
            regions (list): A list of region dictionaries to save.
        """
        # Register required XMP namespaces to ensure they are recognized.
        exiv2.XmpProperties.registerNs(
            "http://www.metadataworkinggroup.com/schemas/regions/", "mwg-rs")
        exiv2.XmpProperties.registerNs(
            "http://ns.adobe.com/xmp/sType/Area#", "stArea")
        img = exiv2.ImageFactory.open(path)
        img.readMetadata()
        xmp = img.xmpData()

        # 1) Remove all existing RegionList entries to prevent conflicts.
        keys_to_delete = [
            d.key() for d in xmp
            if d.key().startswith("Xmp.mwg-rs.Regions/mwg-rs:RegionList")
        ]
        for key in sorted(keys_to_delete, reverse=True):
            xmp_key = exiv2.XmpKey(key)
            it = xmp.findKey(xmp_key)
            if it != xmp.end():
                xmp.erase(it)

        # 2) Recreate the RegionList from the provided regions list.
        if regions:
            # To initialize an XMP list (rdf:Bag), it is necessary to
            # register the key as an array before it can be indexed.
            # Failing to do so causes the "XMP Toolkit error 102:
            # Indexing applied to non-array". A compatible way to do
            # this with the python-exiv2 binding is to assign an
            # XmpTextValue and specify its type as 'Bag', which
            # correctly creates the empty array structure.
            if exiv2 and hasattr(exiv2, 'XmpTextValue'):
                xmp["Xmp.mwg-rs.Regions/mwg-rs:RegionList"] = \
                    exiv2.XmpTextValue("type=Bag")

            for i, region in enumerate(regions):
                # The index for XMP arrays is 1-based.
                base = f"Xmp.mwg-rs.Regions/mwg-rs:RegionList[{i+1}]"
                # A region without a name (MWG allows it) is written
                # without one, so it reads back as the region given to
                # the listeners of notify_regions_saved.
                name = region.get('name')
                if name is not None:
                    xmp[f"{base}/mwg-rs:Name"] = str(name)
                xmp[f"{base}/mwg-rs:Type"] = region.get('type', 'Face')  # Default to 'Face' if type is missing
                area_base = f"{base}/mwg-rs:Area"
                xmp[f"{area_base}/stArea:x"] = str(region.get('x', 0))
                xmp[f"{area_base}/stArea:y"] = str(region.get('y', 0))
                xmp[f"{area_base}/stArea:w"] = str(region.get('w', 0))
                xmp[f"{area_base}/stArea:h"] = str(region.get('h', 0))
                xmp[f"{area_base}/stArea:unit"] = 'normalized'

        img.writeMetadata()

    @staticmethod
    def save_regions(path, regions):
        """
        Saves a list of regions to a file's XMP metadata as MWG Regions.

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
            notify_regions_saved(path, regions)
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
