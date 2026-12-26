"""
Constants Module for Bagheera Image Viewer.

This file centralizes all application-wide constants, settings, and static text.
It is organized into several sections:

- General application information (name, version).
- Configuration paths for settings and cache files.
- Default values for application behavior (e.g., cache sizes, scanner limits).
- UI-related constants (e.g., icon themes, default sizes).
- The language selection; UI strings themselves are translated through the
  KDE-style helpers of the `i18n` module.
"""
import importlib.util
import json
import logging
import os
import shutil
import sys
import threading
import time
import types
import warnings
import contextlib

from PySide6.QtCore import Qt

from bagheerainfo.core.files import replace_file
from bagheerainfo.gui.i18n import set_language as set_info_language

from .. import paths
from .i18n import SYSTEM_LANGUAGE, i18nc, kli18nc, set_language, translated

# --- PLATFORM WORKAROUNDS ---
# Wayland does not reliably support moving/positioning windows programmatically,
# which is used for layout restoration. Forcing X11 via xcb is a workaround.
FORCE_X11 = "--x11" in sys.argv
if FORCE_X11:
    os.environ["QT_QPA_PLATFORM"] = "xcb"

# --- CONFIGURATION ---
PROG_NAME = "Bagheera Image Viewer"
PROG_ID = "bagheeraview"
PROG_VERSION = "2.1.0-beta1"
PROG_AUTHOR = "Ignacio Serantes"
PROG_FILE_NAME = "bagheeraview"  # Executable name for launching new instances
PROG_ORGANIZATION_NAME = 'serantes'
PROG_ORGANIZATION_DOMAIN = 'github.com/serantes'

# --- CACHE SETTINGS ---
# Maximum number of paths to track in the in-memory cache.
CACHE_MAX_SIZE = 10000

# Dynamic RAM limit for thumbnails to avoid swapping on low-end systems.
try:
    # Not with psutil: importing it delays the start of every application.
    _total_ram_bytes = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    # Use 10% of system RAM, clamped between 128MB and 512MB
    CACHE_MAX_RAM_BYTES = int(max(128 * 1024 * 1024,
                                  min(512 * 1024 * 1024, _total_ram_bytes * 0.10)))
except (OSError, ValueError):
    # Fallback to a safe 256MB if the system does not tell it
    CACHE_MAX_RAM_BYTES = 256 * 1024 * 1024

# QPixmapCache limit for painted thumbnails, in KILOBYTES (the unit of
# QPixmapCache.setCacheLimit): the same RAM budget as the thumbnail cache.
PIXMAP_CACHE_LIMIT_KB = CACHE_MAX_RAM_BYTES // 1024

# Minimum percentage of free system RAM required.
# Aggressive cache pruning will trigger if available memory falls below this.
MIN_FREE_RAM_PERCENT = 5.0

# Maximum size of the persistent disk cache file.
# 10 GB limit for persistent cache file
DISK_CACHE_MAX_BYTES = 10 * 1024 * 1024 * 1024

# --- PATHS ---
CONFIG_FILE = f"{PROG_ID}rc"
# The folders follow XDG and can be replaced with the --config-dir and
# --data-dir options (see bagheeraview.paths). The models are shared by
# every data folder.
CONFIG_DIR = paths.config_dir()
CONFIG_PATH = os.path.join(CONFIG_DIR, CONFIG_FILE)

APP_DATA_DIR = paths.data_dir()
MODELS_DIR = paths.models_dir()

CACHE_PATH = os.path.join(APP_DATA_DIR, "thumbnails")

HISTORY_FILE = "history.json"
HISTORY_PATH = os.path.join(APP_DATA_DIR, HISTORY_FILE)
LAYOUTS_DIR = os.path.join(APP_DATA_DIR, "layouts")  # Layouts saving directory
BOOKMARKS_FILE = "favorites.json"
BOOKMARKS_PATH = os.path.join(APP_DATA_DIR, BOOKMARKS_FILE)
DUPLICATE_CACHE_PATH = os.path.join(APP_DATA_DIR, "duplicates")
# Mount points seen so far (see mounts.py).
MOUNT_POINTS_PATH = os.path.join(APP_DATA_DIR, "mount_points.json")
FAISS_EMBEDDINGS_DB_PATH = os.path.join(APP_DATA_DIR, "faiss_embeddings.db")
PERSON_RECOGNITION_PATH = os.path.join(APP_DATA_DIR, "person_recognition")
DUPLICATE_HASH_DB_NAME = b"hashes"
DUPLICATE_EXCEPTIONS_DB_NAME = b"exceptions"
DUPLICATE_PENDING_DB_NAME = b"pending"
DUPLICATE_BKTREE_DB_NAME = b"bktree"
DUPLICATE_HASH_TO_FILES_DB_NAME = b"hash_to_files"
METADATA_DB_NAME = b"metadata"
DIRECTORY_DB_NAME = b"directories"
# Named databases of the thumbnail LMDB environment holding the regions read
# from each file and the thumbnails cropped from them.
REGIONS_DB_NAME = b"regions"
REGION_CROPS_DB_NAME = b"region_crops"
# "size" markers of the CacheWriter items that are not thumbnails (-1 is
# file metadata).
CACHE_WRITE_REGIONS_MARKER = -3
CACHE_WRITE_REGION_CROP_MARKER = -4
# This one removes every entry of some deleted files.
CACHE_FORGET_FILES_MARKER = -5
# RAM budget for the decoded region thumbnails kept in memory.
REGION_CROP_MEMORY_BYTES = 128 * 1024 * 1024
PERSON_RECOGNITION_DB_NAME = b"person_recognition"
DIRECTORY_TAG_INFO = os.path.join(APP_DATA_DIR, "tags information")
TAG_INFO_TEMPLATE = "tag_info_template.md"
TAG_INFO_DB_PATH = os.path.join(APP_DATA_DIR, "tag_information")


# Values set for this session only (e.g. from the command line), by key:
# (session value, saved value or _NOT_SAVED). See set_session_value.
_SESSION_VALUES = {}
_NOT_SAVED = object()


def set_session_value(key, value):
    """Set a configuration value for this session without saving it.

    The configuration file keeps its previous value while the key holds
    this one; once something else changes the key, the new value is saved
    as usual.

    Args:
        key (str): Configuration key.
        value: Value for this session.
    """
    saved = _SESSION_VALUES[key][1] if key in _SESSION_VALUES \
        else APP_CONFIG.get(key, _NOT_SAVED)
    _SESSION_VALUES[key] = (value, saved)
    APP_CONFIG[key] = value


def clear_session_value(key):
    """Save the current value of a key set with set_session_value."""
    _SESSION_VALUES.pop(key, None)


def rename_session_value(key, old, new):
    """Follow the rename of a value of a key set with set_session_value.

    Both the session value and the saved one may name the renamed thing
    (e.g. a library scope): each one that does takes the new name, so the
    session value is still not saved and the saved one is kept.

    Args:
        key (str): Configuration key.
        old: Previous value.
        new: New value.
    """
    if key not in _SESSION_VALUES or old == new:
        return
    session, saved = _SESSION_VALUES[key]
    _SESSION_VALUES[key] = (new if session == old else session,
                            new if saved == old else saved)


def save_app_config():
    """Saves the main application configuration to the JSON file."""
    # What is saved replaces the whole file, with the tags that another
    # application has renamed in it meanwhile.
    follow_saved_tag_renames(APP_CONFIG)
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        config_to_save = APP_CONFIG.copy()
        for key, (session, saved) in _SESSION_VALUES.items():
            if config_to_save.get(key, _NOT_SAVED) == session:
                if saved is _NOT_SAVED:
                    config_to_save.pop(key, None)
                else:
                    config_to_save[key] = saved
        # Default values for session properties must be reset.
        # config_to_save["last_region_type"] = "Face"
        # config_to_save["last_region_name"] = ""
        with replace_file(CONFIG_PATH) as f:
            json.dump(config_to_save, f, indent=4)
    except Exception as e:
        print(f"CRITICAL: Failed to save configuration to {CONFIG_PATH}: {e}")


def change_saved_config(change):
    """Change the configuration file, starting from what it has now.

    For the applications that share the configuration of the viewer:
    APP_CONFIG is what the file had when they started, and saving it whole
    would undo what the viewer has saved meanwhile. APP_CONFIG is not
    changed.

    Args:
        change (Callable[[dict], None]): Receives the configuration of the
            file and changes it in place.

    Returns:
        bool: False when the file could not be read or written (logged); it
        is as it was. Without a file there is nothing to change.
    """
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as file:
            text = file.read()
        config = json.loads(text)
        change(config)
        if config != json.loads(text):
            with replace_file(CONFIG_PATH) as file:
                json.dump(config, file, indent=4)
    except FileNotFoundError:
        return True
    except Exception:  # noqa: BLE001 - what called it goes on
        logging.getLogger(__name__).warning(
            "Could not change the configuration %s", CONFIG_PATH, exc_info=True)
        return False
    return True


# Configuration keys with the names used last in each type of region, kept in
# the attribute of the same name of the main window.
NAME_HISTORY_KEYS = (
    "face_names_history", "pet_names_history", "body_names_history",
    "object_names_history", "landmark_names_history")

# The tags renamed lately, the oldest first: [number, old name, new name].
# Each application that keeps tags in memory applies those with a number
# higher than the last one it has applied, so that what it saves does not
# bring back the old names.
TAG_RENAMES_KEY = "tag_renames"
# Enough for an application left open while many tags are renamed in another.
MAX_TAG_RENAMES = 200


def renamed_tag_value(tag, old_tag, new_tag):
    """Return the name of a tag after renaming ``old_tag``."""
    if tag == old_tag or tag.startswith(old_tag + "/"):
        return new_tag + tag[len(old_tag):]
    return tag


def renamed_tag_list(tags, old_tag, new_tag):
    """Return some tags after renaming ``old_tag``, each one only once."""
    return list(dict.fromkeys(
        renamed_tag_value(tag, old_tag, new_tag) for tag in tags))


def rename_tag_values(config, old_tag, new_tag):
    """Rename a tag in the values of a configuration that hold tags.

    Args:
        config (dict): The configuration, or a part of it, changed in place.
        old_tag (str): The tag renamed.
        new_tag (str): Its new name.
    """
    # Region settings only hold root tags: a root renamed into a hierarchy
    # (e.g. "Person" -> "Family/Person") is kept as its new first level.
    for key in REGION_ROOT_TAG_KEYS:
        value = config.get(key)
        if isinstance(value, str) and value:
            config[key] = normalize_root_tags(", ".join(
                renamed_tag_value(tag.strip(), old_tag, new_tag)
                for tag in value.split(",")))
    remove_duplicate_region_roots(config)

    for key in (*NAME_HISTORY_KEYS, "mru_tags"):
        if isinstance(config.get(key), list):
            config[key] = renamed_tag_list(config[key], old_tag, new_tag)

    # The second one is the tag that the thumbnails are grouped by.
    for key in ("last_region_name", "view_mode_tag"):
        if isinstance(config.get(key), str):
            config[key] = renamed_tag_value(config[key], old_tag, new_tag)

    if isinstance(config.get("history"), list):  # The recent searches.
        from .savedsearches import SearchRenamer
        config["history"] = SearchRenamer(old_tag, new_tag).rename_all(
            config["history"])


def tag_renames(config, after=0):
    """Return the tag renames noted in a configuration.

    Args:
        config (dict): The configuration.
        after (int): Leave out those up to this number.

    Returns:
        list[tuple[int, str, str]]: The number, the old name and the new one
        of each rename, the oldest first.
    """
    noted = config.get(TAG_RENAMES_KEY)
    return [tuple(rename) for rename in (noted if isinstance(noted, list) else ())
            if isinstance(rename, (list, tuple))
            and [type(value) for value in rename] == [int, str, str]
            and rename[0] > after]


def last_tag_rename(config):
    """Return the number of the last tag rename noted; 0 without any."""
    return max((number for number, _old, _new in tag_renames(config)), default=0)


def rename_tag_in_config(config, old_tag, new_tag, number=None):
    """Rename a tag in a configuration and note it down there.

    Args:
        config (dict): The configuration, changed in place.
        old_tag (str): The tag renamed.
        new_tag (str): Its new name.
        number (int | None): The number of the rename in another
            configuration; a new one by default.

    Returns:
        int: The number of the rename.
    """
    rename_tag_values(config, old_tag, new_tag)
    # The time, so that the numbers of a configuration restored from a backup
    # or started again are not used twice.
    number = max(number or time.time_ns(), last_tag_rename(config) + 1)
    renames = [list(rename) for rename in tag_renames(config)]
    config[TAG_RENAMES_KEY] = [
        *renames, [number, old_tag, new_tag]][-MAX_TAG_RENAMES:]
    return number


def follow_saved_tag_renames(config):
    """Apply the tag renames that other applications have noted in the file.

    Args:
        config (dict): The configuration in memory, changed in place.
    """
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as file:
            saved = json.load(file)
        renames = tag_renames(saved, last_tag_rename(config))
    except FileNotFoundError:
        return
    except Exception:  # noqa: BLE001 - what called it goes on
        logging.getLogger(__name__).warning(
            "Could not read the configuration %s", CONFIG_PATH, exc_info=True)
        return
    for number, old_tag, new_tag in renames:
        rename_tag_in_config(config, old_tag, new_tag, number)


# Configuration keys holding the root tags of each region type, with the
# root used when the setting is empty. The order sets the priority applied
# when a root is repeated in several types (the first type keeps it).
REGION_TAG_TYPES = (
    ("person_tags", "Person"),
    ("pet_tags", "Pet"),
    ("body_tags", "Body"),
    ("object_tags", "Object"),
    ("landmark_tags", "Landmark"),
)
REGION_ROOT_TAG_KEYS = tuple(key for key, _default in REGION_TAG_TYPES)

# MWG region types (the "mwg-rs:Type" stored in the XMP data), in display
# order, mapped to the configuration key holding their root tags.
REGION_TYPE_TAG_KEYS = {
    "Face": "person_tags",
    "Pet": "pet_tags",
    "Body": "body_tags",
    "Object": "object_tags",
    "Landmark": "landmark_tags",
}
# Region type assumed when the XMP data does not state one.
DEFAULT_REGION_TYPE = "Face"


def normalize_root_tags(value):
    """Return a comma-separated list of unique top-level tags.

    Region tag settings only accept root tags. Any hierarchical entry such
    as ``People/Family`` is reduced to its first level (``People``) so that
    configurations saved before this restriction keep working.
    """
    if not isinstance(value, str):
        return ""
    roots = []
    for entry in value.split(","):
        levels = [level.strip() for level in entry.split("/") if level.strip()]
        if levels and levels[0] not in roots:
            roots.append(levels[0])
    return ", ".join(roots)


def _split_roots(value):
    return [root.strip() for root in normalize_root_tags(value).split(",")
            if root.strip()]


def remove_duplicate_region_roots(config):
    """Remove roots configured in more than one region type, in place.

    A root tag can only belong to one region type. Following the order of
    ``REGION_TAG_TYPES``, the first type that lists a root keeps it and it
    is dropped from the others.

    Returns:
        list: ``(root, key)`` pairs that were removed.
    """
    seen = set()
    removed = []
    for key in REGION_ROOT_TAG_KEYS:
        value = config.get(key)
        if not isinstance(value, str) or not value.strip():
            continue
        kept = []
        for root in _split_roots(value):
            if root in seen:
                removed.append((root, key))
            else:
                seen.add(root)
                kept.append(root)
        config[key] = ", ".join(kept)
    return removed


def find_duplicate_region_root(values):
    """Return ``(root, first_key, second_key)`` for the first repeated root.

    ``values`` maps each region tag key to its raw setting. Empty settings
    use the type's default root, as the rest of the application does.
    Returns ``None`` when every root belongs to a single type.
    """
    owners = {}
    for key, default in REGION_TAG_TYPES:
        for root in _split_roots(values.get(key, "")) or [default]:
            if root in owners and owners[root] != key:
                return root, owners[root], key
            owners.setdefault(root, key)
    return None


# Roots of each region type by the values of the settings (see
# get_region_roots).
_REGION_ROOTS_CACHE = {}


def get_region_roots(config_key, config=None):
    """Return the effective root tags of a region type.

    An empty setting falls back to the type's default root. Roots already
    owned by a type listed earlier in ``REGION_TAG_TYPES`` are skipped.
    """
    config = APP_CONFIG if config is None else config
    # Resolving each region asks for the roots: parse the settings once
    # for each value they take.
    try:
        cache_key = (config_key,
                     tuple(config.get(key, "") for key in REGION_ROOT_TAG_KEYS))
        roots = _REGION_ROOTS_CACHE.get(cache_key)
    except TypeError:  # Values that cannot be hashed are not cached.
        return _region_roots(config_key, config)
    if roots is None:
        if len(_REGION_ROOTS_CACHE) >= 64:
            _REGION_ROOTS_CACHE.clear()
        roots = _REGION_ROOTS_CACHE[cache_key] = tuple(
            _region_roots(config_key, config))
    return list(roots)


def _region_roots(config_key, config):
    owned = set()
    for key, default in REGION_TAG_TYPES:
        roots = [root for root in
                 (_split_roots(config.get(key, "")) or [default])
                 if root not in owned]
        if key == config_key:
            return roots
        owned.update(roots)
    return []


def deepest_region_tags(tags, roots):
    """Return the deepest tags that belong to ``roots``, sorted.

    A tag belongs to a root when it is the root itself or lies below it. A
    tag is discarded when another tag of the same set lies below it, so
    ``Person`` and ``Person/Family`` disappear in favour of
    ``Person/Family/Juan``. The result is sorted alphabetically, ignoring
    case.
    """
    if not tags or not roots:
        return ()
    matching = {tag for tag in tags
                if any(tag == root or tag.startswith(root + "/")
                       for root in roots)}
    deepest = [tag for tag in matching
               if not any(other.startswith(tag + "/") for other in matching)]
    return tuple(sorted(deepest, key=lambda tag: (tag.casefold(), tag)))


# --- CONFIGURATION LOADING ---
# Keys of the library settings before version 1.4: the folder lists were
# comma separated strings named after duplicate detection, and the visible
# tag filters were global. See migrate_library_config.
_LEGACY_LIBRARY_KEYS = {
    "duplicate_whitelist": "whitelist",
    "duplicate_blacklist": "blacklist",
    "visible_tags_whitelist": "visible_tags_whitelist",
    "visible_tags_blacklist": "visible_tags_blacklist",
}


def _split_folders(value):
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    return list(value) if isinstance(value, (list, tuple)) else []


def migrate_library_config(config):
    """Move the library settings of older versions to the current layout.

    The full library is kept in "library" and the named scopes in
    "library_scopes", with the folder lists as JSON arrays (a comma
    separated string could not hold a folder name with a comma). The old
    keys are removed. imagelibrary reads and writes this layout; this
    function only runs on load, before that module can be imported.

    Args:
        config (dict): Configuration, changed in place.

    Returns:
        bool: Whether anything was migrated.
    """
    changed = False
    library = config.get("library")
    if not isinstance(library, dict):
        library = {}
    for old_key, new_key in _LEGACY_LIBRARY_KEYS.items():
        if old_key not in config:
            continue
        value = config.pop(old_key)
        changed = True
        if new_key in library:
            continue
        if new_key.startswith("visible_tags"):
            # Regular expressions may hold commas: they were always lists.
            library[new_key] = list(value) if isinstance(value, list) else []
        else:
            library[new_key] = _split_folders(value)
    if changed or "library" in config:
        config["library"] = library
    scopes = config.get("library_scopes")
    if isinstance(scopes, dict):
        for scope in scopes.values():
            if not isinstance(scope, dict):
                continue
            for key in ("whitelist", "blacklist"):
                if isinstance(scope.get(key), str):
                    scope[key] = _split_folders(scope[key])
                    changed = True
    return changed


def load_app_config():
    """Loads the main application configuration from the JSON file."""
    if not os.path.exists(CONFIG_PATH):
        return {}
    try:
        with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
            loaded_config = json.load(f)

            # Default values for session properties must be restored.
            loaded_config["next_region_type"] = "Face"
            loaded_config["last_region_name"] = ""

            for key in REGION_ROOT_TAG_KEYS:
                if key in loaded_config:
                    loaded_config[key] = normalize_root_tags(loaded_config[key])
            remove_duplicate_region_roots(loaded_config)
            migrate_library_config(loaded_config)

            return loaded_config
    except (json.JSONDecodeError, OSError):
        # In case of error, return empty config to avoid crash
        return {}


APP_CONFIG = load_app_config()

# The BAGHEERA_LANG environment variable overrides the configured language.
set_language(os.getenv("BAGHEERA_LANG") or APP_CONFIG.get("language", SYSTEM_LANGUAGE))
# The widgets shared with the other applications (information cards,
# aliases) have their own catalog.
set_info_language(os.getenv("BAGHEERA_LANG") or APP_CONFIG.get("language", SYSTEM_LANGUAGE))

# --- UI: ICONS & THEMES ---
ICON_THEME = "bagheeraview"
ICON_THEME_FALLBACK = "org.kde.dolphin"
ICON_THEME_VIEWER = "bagheeraview"
ICON_THEME_VIEWER_FALLBACK = "image"

# --- FILE HANDLING ---
RAW_IMAGE_EXTENSIONS = {
    '.3fr', '.ari', '.arw', '.bay', '.cap', '.cr2', '.cr3', '.dcs',
    '.dcr', '.dng', '.drf', '.eip', '.erf', '.fff', '.gpr', '.iiq',
    '.k25', '.kdc', '.mdc', '.mef', '.mos', '.mrw', '.nef', '.nrw',
    '.obm', '.orf', '.pef', '.ptx', '.pxn', '.r3d', '.raf', '.raw',
    '.rwl', '.rw2', '.rwz', '.sr2', '.srf', '.sti', '.x3f',
}
IMAGE_EXTENSIONS = {
    '.bmp', '.dds', '.gif', '.heic', '.ico', '.icns', '.j2k', '.jp2',
    '.jpeg', '.jpg', '.pbm', '.pgm', '.png', '.ppm', '.tga', '.tiff',
    '.wbmp', '.webp', '.xbm', '.xpm',
} | RAW_IMAGE_EXTENSIONS
IMAGE_MIME_TYPES = "Image files (*" + ' *'.join(IMAGE_EXTENSIONS) + ")"

# Path to KDE's screen configuration file. Used for more accurate screen
# geometry. Maybe needed, maybe not, for calculating screen geometry
KSCREEN_DOCTOR_MARGIN = 0
KWINOUTPUTCONFIG_PATH = os.path.join(os.path.expanduser("~"),
                                     ".config/kwinoutputconfig.json")

# --- EXTERNAL TOOLS ---
# Command definitions for external search tools.
# Looked for, but not loaded: Bagheera Tags does not need it to start.
HAVE_BAGHEERASEARCH_LIB = (
    importlib.util.find_spec("bagheerasearch.core.search_lib") is not None)

BALOOSEARCH_EXEC = shutil.which("baloosearch") or shutil.which("baloosearch6")
SEARCH_CMD = [BALOOSEARCH_EXEC, "--type", "image"] \
    if BALOOSEARCH_EXEC else None

# --- TAGS ---
TAGS_MENU_MAX_ITEMS_DEFAULT = 25

# --- SCANNER SETTINGS ---
SCANNER_SETTINGS_DEFAULTS = {
    "scan_max_level": 0,
    "scan_batch_size": 64,
    "person_tags": "",
    "generation_threads": 4,
    "search_engine": "",
    "face_use_last_name": False,
    "pet_use_last_name": False,
    "body_use_last_name": False,
    "object_use_last_name": False,
    "landmark_use_last_name": False,
    "duplicate_threshold": 90,  # Similarity percentage (50-100)
    "duplicate_method": "histogram_hashing",
    "duplicate_confirm_delete": True,
    "duplicate_transitive_ignore": True,
    "duplicate_group_max_size": 20,  # Max files per group (0 = no limit)
    "default_delete_to_trash": True,
    "regions_reset_to_face": False,
    "next_region_type": "Face",
    "last_region_name": "",
    "similar_threshold": 65,  # Similarity percentage (50-100)
    "duplicate_ai_enabled": True,  # Combine FAISS/MediaPipe similarity with dHash
    "duplicate_ai_threshold": 90,  # AI similarity percentage (70-100)
    "person_recognition_enabled": False,
    "unrecognized_person_tag": "Unrecognized",
    "unrecognized_person_action": "ask",
    "scan_hidden_dirs": False,   # Include hidden directories (starting with '.') in scans
    "scan_hidden_files": False,  # Include hidden files (starting with '.') in scans
}

# --- IMAGE VIEWER DEFAULTS ---
VIEWER_LABEL = "BagheeraView"
VIEWER_FORM_MARGIN = 10

# --- THUMBNAIL GRID DEFAULTS ---
# Default size of the thumbnail widget in the grid view.
THUMBNAILS_DEFAULT_SIZE = 128
# The different size tiers for thumbnails that can be cached.
THUMBNAIL_SIZES = [128, 256, 512]
# The sizes that the initial scanner will generate. A smaller one for the initial
# grid view, and a larger one to have ready for zooming.
SCANNER_GENERATE_SIZES = [128]
THUMBNAILS_MARGIN = 10
THUMBNAILS_REFRESH_INTERVAL_DEFAULT = 200
THUMBNAILS_BG_COLOR_DEFAULT = "#191919"
THUMBNAILS_FILENAME_COLOR_DEFAULT = "#DDDDDD"
THUMBNAILS_TAGS_COLOR_DEFAULT = "#3498db"
THUMBNAILS_RATING_COLOR_DEFAULT = "#f1c40f"
THUMBNAILS_FILENAME_FONT_SIZE_DEFAULT = 8
THUMBNAILS_TOOLTIP_FG_COLOR_DEFAULT = "#DDDDDD"
THUMBNAILS_TOOLTIP_BG_COLOR_DEFAULT = "#333333"
THUMBNAILS_TAGS_FONT_SIZE_DEFAULT = 7
THUMBNAILS_FILENAME_LINES_DEFAULT = 1
THUMBNAILS_FOLDER_NAME_LINES_DEFAULT = 1
THUMBNAILS_TAGS_LINES_DEFAULT = 2
# Largest side of the cached region thumbnails (aspect ratio is kept).
REGION_THUMBNAIL_SIZE = 512
# Margin added around each region when it is cropped, as a percentage of
# the region size on each side.
REGION_THUMBNAIL_MARGIN_DEFAULT = 0
REGION_THUMBNAIL_MARGIN_MAX = 50
VIEWER_WHEEL_SPEED_DEFAULT = 5
VIEWER_AUTO_RESIZE_WINDOW_DEFAULT = True

# --- METADATA ---
# The extended attribute name used for storing tags, following the freedesktop.org spec.
XATTR_NAME = "user.xdg.tags"
RATING_XATTR_NAME = "user.baloo.rating"
XATTR_COMMENT_NAME = "user.xdg.comment"

# --- BEHAVIOR ---
# The initial zoom ratio to use when opening an image, relative to screen size.
ZOOM_DESKTOP_RATIO = 0.93

# --- FACES ---
FACES_MENU_MAX_ITEMS_DEFAULT = 25
FACES_MENU_MAX_ITEMS = APP_CONFIG.get("faces_menu_max_items",
                                      FACES_MENU_MAX_ITEMS_DEFAULT)

# --- FACE DETECTION ---
HAVE_MEDIAPIPE = importlib.util.find_spec("mediapipe") is not None
HAVE_FACE_RECOGNITION = all(
    importlib.util.find_spec(name) is not None
    for name in ("face_recognition", "face_recognition_models")
)
_face_recognition_import_lock = threading.Lock()


def _resource_filename(package, resource):
    """Minimal replacement for pkg_resources.resource_filename."""
    spec = importlib.util.find_spec(package)
    if spec is None:
        raise ModuleNotFoundError(package)
    if spec.submodule_search_locations:
        base = list(spec.submodule_search_locations)[0]
    else:
        base = os.path.dirname(spec.origin)
    return os.path.join(base, resource)


@contextlib.contextmanager
def _pkg_resources_shim():
    """Provide a temporary pkg_resources if the real one is missing.

    face_recognition_models binds resource_filename at import time, so the
    shim is only needed while it is being imported. It is removed afterwards
    so no other library ever sees a half-working pkg_resources.
    """
    try:
        import pkg_resources  # noqa: F401
    except ImportError:
        shim = types.ModuleType("pkg_resources")
        shim.resource_filename = _resource_filename
        sys.modules["pkg_resources"] = shim
        try:
            yield
        finally:
            sys.modules.pop("pkg_resources", None)
    else:
        yield


def _load_face_recognition():
    """Return the face_recognition module, or None if it is unusable."""
    # face_recognition calls quit() (SystemExit) when its models are missing,
    # so check for both modules before importing it.
    for name in ("face_recognition", "face_recognition_models"):
        if importlib.util.find_spec(name) is None:
            return None
    with _face_recognition_import_lock:
        try:
            # face_recognition_models (third-party) still imports pkg_resources.
            with warnings.catch_warnings():
                warnings.filterwarnings(
                    "ignore",
                    message="pkg_resources is deprecated as an API",
                    category=Warning,
                )
                with _pkg_resources_shim():
                    import face_recognition as fr
        except (Exception, SystemExit) as error:
            logging.getLogger(__name__).warning(
                "Could not load face_recognition: %s", error)
            return None
        if not hasattr(fr, "face_locations"):
            logging.getLogger(__name__).warning(
                "face_recognition does not provide face_locations")
            return None
        return fr


MEDIAPIPE_FACE_MODEL_PATH = os.path.join(
    MODELS_DIR, "blaze_face_short_range.tflite")
MEDIAPIPE_FACE_MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/face_detector/"
    "blaze_face_short_range/float16/1/blaze_face_short_range.tflite"
)
MEDIAPIPE_FACE_MODEL_SHA256 = (
    "b4578f35940bf5a1a655214a1cce5cab13eba73c1297cd78e1a04c2380b0152f")

MEDIAPIPE_OBJECT_MODEL_PATH = os.path.join(
    MODELS_DIR, "efficientdet_lite0.tflite")
MEDIAPIPE_OBJECT_MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/object_detector/"
    "efficientdet_lite0/float16/1/efficientdet_lite0.tflite"
)
MEDIAPIPE_OBJECT_MODEL_SHA256 = (
    "4b59100025bea1235a84c1038879a6cccc9f6c49f5e41144e91e74d99e780993")

# Ordered list of available detection engines. The first one found will be the default.
# MediaPipe is generally preferred for its performance.
AVAILABLE_FACE_ENGINES = []
if HAVE_MEDIAPIPE:
    AVAILABLE_FACE_ENGINES.append("mediapipe")
if HAVE_FACE_RECOGNITION:
    AVAILABLE_FACE_ENGINES.append("face_recognition")

AVAILABLE_PET_ENGINES = []
if HAVE_MEDIAPIPE:
    AVAILABLE_PET_ENGINES.append("mediapipe")

AVAILABLE_BODY_ENGINES = []
if HAVE_MEDIAPIPE:
    AVAILABLE_BODY_ENGINES.append("mediapipe")

# Determine the default engine. This can be overridden by user config.
DEFAULT_FACE_ENGINE = AVAILABLE_FACE_ENGINES[0] if AVAILABLE_FACE_ENGINES else None
DEFAULT_PET_ENGINE = AVAILABLE_PET_ENGINES[0] if AVAILABLE_PET_ENGINES else None

# --- Data roles for the thumbnail model ---
PATH_ROLE = Qt.UserRole + 1
MTIME_ROLE = Qt.UserRole + 2
TAGS_ROLE = Qt.UserRole + 3
RATING_ROLE = Qt.UserRole + 4
ITEM_TYPE_ROLE = Qt.UserRole + 5
DIR_ROLE = Qt.UserRole + 6
INODE_ROLE = Qt.UserRole + 7
DEVICE_ROLE = Qt.UserRole + 8
IMAGE_DATA_ROLE = Qt.UserRole + 9
GROUP_NAME_ROLE = Qt.UserRole + 10
GPS_STATUS_ROLE = Qt.UserRole + 11
# Region thumbnails: the region's cache key and its region dictionary.
REGION_KEY_ROLE = Qt.UserRole + 12
REGION_ROLE = Qt.UserRole + 13
# Keys the flat view sorts by, compared by Qt itself: the lowercase file
# name and the modification time. Directory navigation rows get keys that
# keep them first (see app._set_navigation_sort_keys).
NAME_SORT_ROLE = Qt.UserRole + 14
DATE_SORT_ROLE = Qt.UserRole + 15

# --- Data roles for the tag and region trees ---
# Alias nodes, real name marks and comparison forms: shared with the other
# applications (see bagheerainfo.gui.roles).
from bagheerainfo.gui.roles import (  # noqa: E402,F401
    ALIAS_OF_ROLE, NORMALIZED_TEXT_ROLE, REAL_NAME_ROLE)

HAVE_IMAGEHASH = importlib.util.find_spec("imagehash") is not None

# --- DUPLICATE DETECTION ---
HAVE_DUPLICATE_RESNET_LIBS = all(
    importlib.util.find_spec(lib) is not None
    for lib in ["torch", "torchvision", "numpy", "sklearn"]
)

# Detection methods when a duplicate pair is reported. A pair may be found by
# the perceptual hash pipeline ("hash"), by the FAISS/MediaPipe embedding
# pipeline ("ai") or by both ("both").
DUPLICATE_METHOD_HASH = "hash"
DUPLICATE_METHOD_AI = "ai"
DUPLICATE_METHOD_BOTH = "both"

# Whether the FAISS/MediaPipe similarity pipeline is available at runtime.
HAVE_FAISS_LIBS = all(
    importlib.util.find_spec(lib) is not None
    for lib in ["faiss", "mediapipe"]
)

# Default AI similarity threshold and number of nearest neighbours used when
# comparing all image pairs during duplicate detection.
DUPLICATE_AI_THRESHOLD_DEFAULT = 80
DUPLICATE_AI_TOPK_DEFAULT = 10

MAX_DHASH_DISTANCE = 64  # For 64-bit dHash

DEFAULT_FACE_BOX_COLOR = "#FFFFFF"
# Load preferred engine from config, or use the default.
FACE_DETECTION_ENGINE = APP_CONFIG.get("face_detection_engine",
                                       DEFAULT_FACE_ENGINE)
PET_DETECTION_ENGINE = APP_CONFIG.get("pet_detection_engine",
                                      DEFAULT_PET_ENGINE)

DEFAULT_PET_BOX_COLOR = "#98FB98"  # PaleGreen
DEFAULT_BODY_BOX_COLOR = "#FF4500"  # OrangeRed
DEFAULT_OBJECT_BOX_COLOR = "#FFD700"  # Gold
DEFAULT_LANDMARK_BOX_COLOR = "#00BFFF"  # DeepSkyBlue
# --- SHORTCUTS ---
# Action descriptions are KLazyLocalizedString objects: their value is the
# English text (stored as is in the configuration) and they are translated
# when shown. Categories are plain identifiers translated through
# SHORTCUT_CATEGORIES.
GLOBAL_ACTIONS = {
    "quit_app": (kli18nc("@action shortcut description", "Quit Application"), "Global"),
    "toggle_visibility": (kli18nc("@action shortcut description", "Toggle Visibility"), "Global"),
    "close_all_viewers": (kli18nc("@action shortcut description", "Close All Viewers"), "Global"),
    "load_more_images": (kli18nc("@action shortcut description", "Load More Images"), "File"),
    "load_all_images": (kli18nc("@action shortcut description", "Load All Images"), "File"),
    "save_layout": (kli18nc("@action shortcut description", "Save Layout"), "File"),
    "load_layout": (kli18nc("@action shortcut description", "Load Layout"), "File"),
    "open_folder": (kli18nc("@action shortcut description", "Open Folder"), "File"),
    "move_to_trash": (kli18nc("@action shortcut description", "Move to Trash"), "File"),
    "delete_permanently": (kli18nc("@action shortcut description", "Delete Permanently"), "File"),
    "rename_image": (kli18nc("@action shortcut description", "Rename Image"), "Actions"),
    "hard_refresh_content": (kli18nc("@action shortcut description", "Hard Refresh Content"), "Actions"),
    "refresh_content": (kli18nc("@action shortcut description", "Refresh Content"), "Actions"),
    "first_image": (kli18nc("@action shortcut description", "First Image"), "Navigation"),
    "last_image": (kli18nc("@action shortcut description", "Last Image"), "Navigation"),
    "prev_page": (kli18nc("@action shortcut description", "Previous Page"), "Navigation"),
    "next_page": (kli18nc("@action shortcut description", "Next Page"), "Navigation"),
    "go_up_folder": (kli18nc("@action shortcut description", "Go Up Folder"), "Navigation"),
    "previous_folder": (kli18nc("@action shortcut description", "Previous Folder"), "Navigation"),
    "next_folder": (kli18nc("@action shortcut description", "Next Folder"), "Navigation"),
    "zoom_in": (kli18nc("@action shortcut description", "Zoom In"), "Navigation"),
    "zoom_out": (kli18nc("@action shortcut description", "Zoom Out"), "Navigation"),
    "toggle_faces": (kli18nc("@action shortcut description", "Show Faces"), "View"),
    "show_tags_tab": (kli18nc("@action shortcut description", "Show Tags Tab"), "Tabs"),
    "show_info_tab": (kli18nc("@action shortcut description", "Show Information Tab"), "Tabs"),
    "show_filter_tab": (kli18nc("@action shortcut description", "Show Filter Tab"), "Tabs"),
    "show_bookmarks_tab": (kli18nc("@action shortcut description", "Show Bookmarks Tab"), "Tabs"),
    "show_history_tab": (kli18nc("@action shortcut description", "Show History Tab"), "Tabs"),
    "show_layouts_tab": (kli18nc("@action shortcut description", "Show Layouts Tab"), "Tabs"),
    "show_maps_tab": (kli18nc("@action shortcut description", "Show Maps Tab"), "Tabs"),
    "show_regions_tab": (kli18nc("@action shortcut description", "Show Regions Tab"), "Tabs"),
    "select_all": (kli18nc("@action shortcut description", "Select All"), "Selection"),
    "select_none": (kli18nc("@action shortcut description", "Select None"), "Selection"),
    "invert_selection": (kli18nc("@action shortcut description", "Invert Selection"), "Selection"),
}

DEFAULT_GLOBAL_SHORTCUTS = {
    # action_name: (key, mods, ignore_if_typing)
    "quit_app": (Qt.Key_Q, Qt.ControlModifier, False),
    "toggle_visibility": (Qt.Key_H, Qt.ControlModifier, False),
    "close_all_viewers": (Qt.Key_Q, Qt.ShiftModifier, False),
    "load_more_images": (Qt.Key_D, Qt.ControlModifier, True),
    "load_all_images": (Qt.Key_D, Qt.ControlModifier | Qt.ShiftModifier, True),
    "save_layout": (Qt.Key_S, Qt.NoModifier, True),
    "load_layout": (Qt.Key_L, Qt.NoModifier, True),
    "open_folder": (Qt.Key_F, Qt.ControlModifier, True),
    "move_to_trash": (Qt.Key_Delete, Qt.NoModifier, True),
    "delete_permanently": (Qt.Key_Delete, Qt.ShiftModifier, True),
    "rename_image": (Qt.Key_F2, Qt.NoModifier, True),
    "hard_refresh_content": (Qt.Key_F5, Qt.ControlModifier, True),
    "refresh_content": (Qt.Key_F5, Qt.NoModifier, True),
    "first_image": (Qt.Key_Home, Qt.NoModifier, True),
    "last_image": (Qt.Key_End, Qt.NoModifier, True),
    "prev_page": (Qt.Key_PageUp, Qt.NoModifier, True),
    "next_page": (Qt.Key_PageDown, Qt.NoModifier, True),
    "go_up_folder": (Qt.Key_Up, Qt.ControlModifier | Qt.ShiftModifier, True),
    "previous_folder": (Qt.Key_Left, Qt.ControlModifier | Qt.ShiftModifier, True),
    "next_folder": (Qt.Key_Right, Qt.ControlModifier | Qt.ShiftModifier, True),
    "zoom_in": (Qt.Key_Plus, Qt.NoModifier, True),
    "zoom_out": (Qt.Key_Minus, Qt.NoModifier, True),
    "toggle_faces": (Qt.Key_F7, Qt.NoModifier, True),
    "show_tags_tab": (Qt.Key_T, Qt.ControlModifier | Qt.ShiftModifier, True),
    "show_info_tab": (Qt.Key_I, Qt.ControlModifier | Qt.ShiftModifier, True),
    "show_filter_tab": (Qt.Key_F, Qt.ControlModifier | Qt.ShiftModifier, True),
    "show_bookmarks_tab": (Qt.Key_B, Qt.ControlModifier | Qt.ShiftModifier, True),
    "show_history_tab": (Qt.Key_H, Qt.ControlModifier | Qt.ShiftModifier, True),
    "show_layouts_tab": (Qt.Key_L, Qt.ControlModifier | Qt.ShiftModifier, True),
    "show_maps_tab": (Qt.Key_M, Qt.ControlModifier | Qt.ShiftModifier, True),
    "show_regions_tab": (Qt.Key_R, Qt.ControlModifier | Qt.ShiftModifier, True),
    "select_all": (Qt.Key_A, Qt.ControlModifier, True),
    "select_none": (Qt.Key_A, Qt.ControlModifier | Qt.ShiftModifier, True),
    "invert_selection": (Qt.Key_I, Qt.ControlModifier, True),
}

VIEWER_ACTIONS = {
    "close": (kli18nc("@action shortcut description", "Close Viewer / Exit Fullscreen"), "Window"),
    "next": (kli18nc("@action shortcut description", "Next Image"), "Navigation"),
    "prev": (kli18nc("@action shortcut description", "Previous Image"), "Navigation"),
    "rename": (kli18nc("@action shortcut description", "Rename Image"), "File"),
    "toggle_statusbar": (kli18nc("@action shortcut description", "Toggle Status Bar"), "View"),
    "toggle_filmstrip": (kli18nc("@action shortcut description", "Toggle Filmstrip"), "View"),
    "slideshow": (kli18nc("@action shortcut description", "Toggle Slideshow"), "View"),
    "slideshow_reverse": (kli18nc("@action shortcut description", "Toggle Reverse Slideshow"), "View"),
    "toggle_faces": (kli18nc("@action shortcut description", "Show Faces"), "View"),
    "fullscreen": (kli18nc("@action shortcut description", "Toggle Fullscreen"), "Window"),
    "detect_faces": (kli18nc("@action shortcut description", "Detect Faces"), "Actions"),
    "detect_pets": (kli18nc("@action shortcut description", "Detect Pets"), "Actions"),
    "fast_tag": (kli18nc("@action shortcut description", "Quick Tags"), "Actions"),
    **{
        f"rating_{rating}": (kli18nc("@action shortcut description", "Set rating to %1", rating), "Actions")
        for rating in range(1, 11)
    },
    "delete_rating": (kli18nc("@action shortcut description", "Delete rating"), "Actions"),
    "detect_bodies": (kli18nc("@action shortcut description", "Detect Bodies"), "Actions"),
    "rotate_right": (kli18nc("@action shortcut description", "Rotate Right"), "Transform"),
    "rotate_left": (kli18nc("@action shortcut description", "Rotate Left"), "Transform"),
    "zoom_in": (kli18nc("@action shortcut description", "Zoom In"), "Transform"),
    "zoom_out": (kli18nc("@action shortcut description", "Zoom Out"), "Transform"),
    "reset_zoom": (kli18nc("@action shortcut description", "Reset Zoom (100%)"), "Transform"),
    "zoom_to_region": (kli18nc("@action shortcut description", "Zoom to Highlighted Region"), "Transform"),
    "toggle_animation": (kli18nc("@action shortcut description", "Pause/Resume Animation"), "Playback"),
    "properties": (kli18nc("@action shortcut description", "Properties"), "File"),
    "toggle_visibility": (kli18nc("@action shortcut description", "Show/Hide Main Window"), "Window"),
    "toggle_crop": (kli18nc("@action shortcut description", "Toggle Crop Mode"), "Edit"),
    "save_crop": (kli18nc("@action shortcut description", "Save Cropped Image"), "File"),
    "copy_image": (kli18nc("@action shortcut description", "Copy Image to Clipboard"), "Edit"),
    "copy_path": (kli18nc("@action shortcut description", "Copy File Path"), "Edit"),
    "compare_1": (kli18nc("@action shortcut description", "Single View"), "View"),
    "compare_2": (kli18nc("@action shortcut description", "Compare 2 Images"), "View"),
    "compare_3": (kli18nc("@action shortcut description", "Compare 3 Images"), "View"),
    "compare_4": (kli18nc("@action shortcut description", "Compare 4 Images"), "View"),
    "link_panes": (kli18nc("@action shortcut description", "Link Panes"), "View"),
}

DEFAULT_VIEWER_SHORTCUTS = {
    # action_name: (key, mods)
    "close": (Qt.Key_Escape, Qt.NoModifier),
    "next": (Qt.Key_Space, Qt.NoModifier),
    "prev": (Qt.Key_Backspace, Qt.NoModifier),
    "rename": (Qt.Key_F2, Qt.NoModifier),
    "toggle_statusbar": (Qt.Key_F3, Qt.NoModifier),
    "toggle_filmstrip": (Qt.Key_F4, Qt.NoModifier),
    "slideshow": (Qt.Key_F6, Qt.NoModifier),
    "slideshow_reverse": (Qt.Key_F6, Qt.ShiftModifier),
    "toggle_faces": (Qt.Key_F8, Qt.NoModifier),
    "fullscreen": (Qt.Key_F11, Qt.NoModifier),
    "detect_faces": (Qt.Key_F, Qt.NoModifier),
    "detect_pets": (Qt.Key_P, Qt.NoModifier),
    "detect_bodies": (Qt.Key_B, Qt.NoModifier),
    "fast_tag": (Qt.Key_T, Qt.NoModifier),
    **{
        f"rating_{rating}": (getattr(Qt, f"Key_{rating % 10}"), Qt.NoModifier)
        for rating in range(1, 11)
    },
    "delete_rating": (Qt.Key_0, Qt.ControlModifier),
    "rotate_right": (Qt.Key_Plus, Qt.ControlModifier),
    "rotate_left": (Qt.Key_Minus, Qt.ControlModifier),
    "zoom_in": (Qt.Key_Plus, Qt.NoModifier),
    "zoom_out": (Qt.Key_Minus, Qt.NoModifier),
    "reset_zoom": (Qt.Key_Z, Qt.NoModifier),
    "zoom_to_region": (Qt.Key_Z, Qt.ShiftModifier),
    "toggle_animation": (Qt.Key_P, Qt.ShiftModifier),
    "properties": (Qt.Key_Return, Qt.AltModifier),
    "toggle_visibility": (Qt.Key_H, Qt.ControlModifier),
    "toggle_crop": (Qt.Key_C, Qt.NoModifier),
    "save_crop": (Qt.Key_S, Qt.ControlModifier),
    "compare_1": (Qt.Key_F1, Qt.AltModifier),
    "compare_2": (Qt.Key_F2, Qt.AltModifier),
    "compare_3": (Qt.Key_F3, Qt.AltModifier),
    "compare_4": (Qt.Key_F4, Qt.AltModifier),
    "link_panes": (Qt.Key_L, Qt.AltModifier),
}


DEFAULT_DIALOG_SHORTCUTS = {
    # action_name: (key, mods)
    # ``Qt.Key_Equal`` is kept as a hard-coded alias of ``dup_zoom_in`` and
    # ``sim_zoom_in`` (it is the unshifted '+' key on most layouts) and is
    # therefore not part of the configurable shortcuts.
    "dup_delete_left": (Qt.Key_U, Qt.NoModifier),
    "dup_delete_right": (Qt.Key_I, Qt.NoModifier),
    "dup_keep_both": (Qt.Key_O, Qt.NoModifier),
    "dup_keep_group": (Qt.Key_G, Qt.NoModifier),
    "dup_skip": (Qt.Key_P, Qt.NoModifier),
    "dup_undo": (Qt.Key_Backspace, Qt.NoModifier),
    "dup_zoom_in": (Qt.Key_Plus, Qt.NoModifier),
    "dup_zoom_out": (Qt.Key_Minus, Qt.NoModifier),
    "dup_reset_zoom": (Qt.Key_Z, Qt.NoModifier),
    "dup_toggle_fit": (Qt.Key_Z, Qt.ControlModifier),
    "dup_swap_layers": (Qt.Key_S, Qt.NoModifier),
    "dup_link_panes": (Qt.Key_L, Qt.NoModifier),
    "dup_overwrite": (Qt.Key_W, Qt.NoModifier),
    "sim_zoom_in": (Qt.Key_Plus, Qt.NoModifier),
    "sim_zoom_out": (Qt.Key_Minus, Qt.NoModifier),
    "sim_reset_zoom": (Qt.Key_Z, Qt.NoModifier),
    "sim_toggle_fit": (Qt.Key_Z, Qt.ControlModifier),
}

DIALOG_ACTIONS = {
    "dup_delete_left": (kli18nc("@action shortcut description", "Delete Left Image"), "Duplicates"),
    "dup_delete_right": (kli18nc("@action shortcut description", "Delete Right Image"), "Duplicates"),
    "dup_keep_both": (kli18nc("@action shortcut description", "Keep Both"), "Duplicates"),
    "dup_keep_group": (kli18nc("@action shortcut description", "Keep Whole Group"), "Duplicates"),
    "dup_skip": (kli18nc("@action shortcut description", "Skip"), "Duplicates"),
    "dup_undo": (kli18nc("@action shortcut description", "Undo Last Action"), "Duplicates"),
    "dup_zoom_in": (kli18nc("@action shortcut description", "Zoom In"), "Duplicates"),
    "dup_zoom_out": (kli18nc("@action shortcut description", "Zoom Out"), "Duplicates"),
    "dup_reset_zoom": (kli18nc("@action shortcut description", "Reset Zoom"), "Duplicates"),
    "dup_toggle_fit": (kli18nc("@action shortcut description", "Toggle Fit / 1:1"), "Duplicates"),
    "dup_swap_layers": (kli18nc("@action shortcut description", "Swap Overlay Layers"), "Duplicates"),
    "dup_link_panes": (kli18nc("@action shortcut description", "Link Panes"), "Duplicates"),
    "dup_overwrite": (kli18nc("@action shortcut description", "Overwrite Selected Over Other"), "Duplicates"),
    "sim_zoom_in": (kli18nc("@action shortcut description", "Zoom In"), "Similar"),
    "sim_zoom_out": (kli18nc("@action shortcut description", "Zoom Out"), "Similar"),
    "sim_reset_zoom": (kli18nc("@action shortcut description", "Reset Zoom"), "Similar"),
    "sim_toggle_fit": (kli18nc("@action shortcut description", "Toggle Fit to Screen"), "Similar"),
}

SHORTCUT_CATEGORIES = {
    "Global": kli18nc("@title:group shortcut category", "Global"),
    "File": kli18nc("@title:group shortcut category", "File"),
    "Actions": kli18nc("@title:group shortcut category", "Actions"),
    "Navigation": kli18nc("@title:group shortcut category", "Navigation"),
    "View": kli18nc("@title:group shortcut category", "View"),
    "Tabs": kli18nc("@title:group shortcut category", "Tabs"),
    "Selection": kli18nc("@title:group shortcut category", "Selection"),
    "Window": kli18nc("@title:group shortcut category", "Window"),
    "Transform": kli18nc("@title:group shortcut category", "Transform"),
    "Playback": kli18nc("@title:group shortcut category", "Playback"),
    "Edit": kli18nc("@title:group shortcut category", "Edit"),
    "Duplicates": kli18nc("@title:group shortcut category", "Duplicates"),
    "Similar": kli18nc("@title:group shortcut category", "Similar"),
    "Viewer": kli18nc("@title:group shortcut category", "Viewer"),
}


def shortcut_action_text(actions, action, fallback=""):
    """Return the translated description of a shortcut action.

    Args:
        actions (dict): GLOBAL_ACTIONS, VIEWER_ACTIONS or DIALOG_ACTIONS.
        action (str): The action identifier.
        fallback (str): Text returned when the action is unknown.
    """
    entry = actions.get(action)
    return translated(entry[0]) if entry else fallback


def shortcut_category_text(category):
    """Return the translated name of a shortcut category identifier."""
    return translated(SHORTCUT_CATEGORIES.get(category, category))


# --- TEXT CONSTANTS ---
# User-visible strings are not stored here: they are written in English in
# the code and translated with the KDE-style helpers of the i18n module
# (gettext domain "bagheeraview", catalogs in po/<lang>/bagheeraview.po).

# Languages offered in the UI. "system" follows the desktop locale, as KDE
# applications do; the others override it.
SUPPORTED_LANGUAGES = {
    SYSTEM_LANGUAGE: i18nc("@item:inmenu Follow the system language", "System"),
    "en": "English",
    "es": "Español",
    "gl": "Galego"
}

# Default language for configuration
DEFAULT_LANGUAGE = SYSTEM_LANGUAGE
