"""
Constants Module for Bagheera Image Viewer.

This file centralizes all application-wide constants, settings, and static text.
It is organized into several sections:

- General application information (name, version).
- Configuration paths for settings and cache files.
- Default values for application behavior (e.g., cache sizes, scanner limits).
- UI-related constants (e.g., icon themes, default sizes).
- A `UITexts` class that provides internationalized strings for the UI based
  on the current language configuration.
"""
import importlib.util
import json
import logging
import os
import shutil
import sys
import threading
import types
import warnings
import contextlib

from PySide6.QtCore import Qt

# --- PLATFORM WORKAROUNDS ---
# Wayland does not reliably support moving/positioning windows programmatically,
# which is used for layout restoration. Forcing X11 via xcb is a workaround.
FORCE_X11 = "--x11" in sys.argv
if FORCE_X11:
    os.environ["QT_QPA_PLATFORM"] = "xcb"

# --- CONFIGURATION ---
PROG_NAME = "Bagheera Image Viewer"
PROG_ID = "bagheeraview"
PROG_VERSION = "1.2.0"
PROG_AUTHOR = "Ignacio Serantes"
PROG_FILE_NAME = "bagheeraview"  # Executable name for launching new instances
PROG_ORGANIZATION_NAME = 'serantes'
PROG_ORGANIZATION_DOMAIN = 'github.com/serantes'

# --- CACHE SETTINGS ---
# Maximum number of paths to track in the in-memory cache.
CACHE_MAX_SIZE = 10000

# Dynamic RAM limit for thumbnails to avoid swapping on low-end systems.
try:
    import psutil
    _total_ram_bytes = psutil.virtual_memory().total
    # Use 10% of system RAM, clamped between 128MB and 512MB
    CACHE_MAX_RAM_BYTES = int(max(128 * 1024 * 1024,
                                  min(512 * 1024 * 1024, _total_ram_bytes * 0.10)))
except (ImportError, Exception):
    # Fallback to a safe 256MB if psutil is missing or fails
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
CONFIG_LOCATION = os.environ.get('XDG_CONFIG_HOME')
CONFIG_DIR = os.path.join(CONFIG_LOCATION, 'iserantes', PROG_ID)
CONFIG_PATH = os.path.join(CONFIG_DIR, CONFIG_FILE)

APP_DATA_LOCATION = os.path.expanduser('~/.local/share')
APP_DATA_DIR = os.path.join(APP_DATA_LOCATION, 'iserantes', PROG_ID)

CACHE_PATH = os.path.join(APP_DATA_DIR, "thumbnails")

HISTORY_FILE = "history.json"
HISTORY_PATH = os.path.join(APP_DATA_DIR, HISTORY_FILE)
LAYOUTS_DIR = os.path.join(APP_DATA_DIR, "layouts")  # Layouts saving directory
BOOKMARKS_FILE = "favorites.json"
BOOKMARKS_PATH = os.path.join(APP_DATA_DIR, BOOKMARKS_FILE)
DUPLICATE_CACHE_PATH = os.path.join(APP_DATA_DIR, "duplicates")
FAISS_EMBEDDINGS_DB_PATH = os.path.join(APP_DATA_DIR, "faiss_embeddings.db")
PERSON_RECOGNITION_PATH = os.path.join(APP_DATA_DIR, "person_recognition")
DUPLICATE_HASH_DB_NAME = b"hashes"
DUPLICATE_EXCEPTIONS_DB_NAME = b"exceptions"
DUPLICATE_PENDING_DB_NAME = b"pending"
DUPLICATE_BKTREE_DB_NAME = b"bktree"
DUPLICATE_HASH_TO_FILES_DB_NAME = b"hash_to_files"
METADATA_DB_NAME = b"metadata"
DIRECTORY_DB_NAME = b"directories"
PERSON_RECOGNITION_DB_NAME = b"person_recognition"
DIRECTORY_TAG_INFO = os.path.join(APP_DATA_DIR, "tags information")
TAG_INFO_TEMPLATE = "tag_info_template.md"
TAG_INFO_DB_PATH = os.path.join(APP_DATA_DIR, "tag_information")


def save_app_config():
    """Saves the main application configuration to the JSON file."""
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        config_to_save = APP_CONFIG.copy()
        # Default values for session properties must be reset.
        # config_to_save["last_region_type"] = "Face"
        # config_to_save["last_region_name"] = ""
        with open(CONFIG_PATH, 'w', encoding='utf-8') as f:
            json.dump(config_to_save, f, indent=4)
    except Exception as e:
        print(f"CRITICAL: Failed to save configuration to {CONFIG_PATH}: {e}")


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


def get_region_roots(config_key, config=None):
    """Return the effective root tags of a region type.

    An empty setting falls back to the type's default root. Roots already
    owned by a type listed earlier in ``REGION_TAG_TYPES`` are skipped.
    """
    config = APP_CONFIG if config is None else config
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

            return loaded_config
    except (json.JSONDecodeError, OSError):
        # In case of error, return empty config to avoid crash
        return {}


APP_CONFIG = load_app_config()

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
try:
    import bagheerasearch.core.search_lib.search  # noqa: F401
    HAVE_BAGHEERASEARCH_LIB = True
except ImportError:
    HAVE_BAGHEERASEARCH_LIB = False
    pass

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
    "duplicate_whitelist": "",
    "duplicate_blacklist": "",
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
    APP_DATA_DIR, "blaze_face_short_range.tflite")
MEDIAPIPE_FACE_MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/face_detector/"
    "blaze_face_short_range/float16/1/blaze_face_short_range.tflite"
)

MEDIAPIPE_OBJECT_MODEL_PATH = os.path.join(
    APP_DATA_DIR, "efficientdet_lite0.tflite")
MEDIAPIPE_OBJECT_MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/object_detector/"
    "efficientdet_lite0/float16/1/efficientdet_lite0.tflite"
)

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
GLOBAL_ACTIONS = {
    "quit_app": ("Quit Application", "Global"),
    "toggle_visibility": ("Toggle Visibility", "Global"),
    "close_all_viewers": ("Close All Viewers", "Global"),
    "load_more_images": ("Load More Images", "File"),
    "load_all_images": ("Load All Images", "File"),
    "save_layout": ("Save Layout", "File"),
    "load_layout": ("Load Layout", "File"),
    "open_folder": ("Open Folder", "File"),
    "move_to_trash": ("Move to Trash", "File"),
    "delete_permanently": ("Delete Permanently", "File"),
    "rename_image": ("Rename Image", "Actions"),
    "hard_refresh_content": ("Hard Refresh Content", "Actions"),
    "refresh_content": ("Refresh Content", "Actions"),
    "first_image": ("First Image", "Navigation"),
    "last_image": ("Last Image", "Navigation"),
    "prev_page": ("Previous Page", "Navigation"),
    "next_page": ("Next Page", "Navigation"),
    "zoom_in": ("Zoom In", "Navigation"),
    "zoom_out": ("Zoom Out", "Navigation"),
    "toggle_faces": ("Show Faces", "View"),
    "show_tags_tab": ("Show Tags Tab", "Tabs"),
    "show_info_tab": ("Show Information Tab", "Tabs"),
    "show_filter_tab": ("Show Filter Tab", "Tabs"),
    "show_bookmarks_tab": ("Show Bookmarks Tab", "Tabs"),
    "show_history_tab": ("Show History Tab", "Tabs"),
    "show_layouts_tab": ("Show Layouts Tab", "Tabs"),
    "show_maps_tab": ("Show Maps Tab", "Tabs"),
    "select_all": ("Select All", "Selection"),
    "select_none": ("Select None", "Selection"),
    "invert_selection": ("Invert Selection", "Selection"),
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
    "select_all": (Qt.Key_A, Qt.ControlModifier, True),
    "select_none": (Qt.Key_A, Qt.ControlModifier | Qt.ShiftModifier, True),
    "invert_selection": (Qt.Key_I, Qt.ControlModifier, True),
}

VIEWER_ACTIONS = {
    "close": ("Close Viewer / Exit Fullscreen", "Window"),
    "next": ("Next Image", "Navigation"),
    "prev": ("Previous Image", "Navigation"),
    "rename": ("Rename Image", "File"),
    "toggle_statusbar": ("Toggle Status Bar", "View"),
    "toggle_filmstrip": ("Toggle Filmstrip", "View"),
    "slideshow": ("Toggle Slideshow", "View"),
    "slideshow_reverse": ("Toggle Reverse Slideshow", "View"),
    "toggle_faces": ("Show Faces", "View"),
    "fullscreen": ("Toggle Fullscreen", "Window"),
    "detect_faces": ("Detect Faces", "Actions"),
    "detect_pets": ("Detect Pets", "Actions"),
    "fast_tag": ("Quick Tags", "Actions"),
    **{
        f"rating_{rating}": (f"Set rating to {rating}", "Actions")
        for rating in range(1, 11)
    },
    "delete_rating": ("Delete rating", "Actions"),
    "detect_bodies": ("Detect Bodies", "Actions"),
    "rotate_right": ("Rotate Right", "Transform"),
    "rotate_left": ("Rotate Left", "Transform"),
    "zoom_in": ("Zoom In", "Transform"),
    "zoom_out": ("Zoom Out", "Transform"),
    "reset_zoom": ("Reset Zoom (100%)", "Transform"),
    "toggle_animation": ("Pause/Resume Animation", "Playback"),
    "properties": ("Properties", "File"),
    "toggle_visibility": ("Show/Hide Main Window", "Window"),
    "toggle_crop": ("Toggle Crop Mode", "Edit"),
    "save_crop": ("Save Cropped Image", "File"),
    "copy_image": ("Copy Image to Clipboard", "Edit"),
    "copy_path": ("Copy File Path", "Edit"),
    "compare_1": ("Single View", "View"),
    "compare_2": ("Compare 2 Images", "View"),
    "compare_4": ("Compare 4 Images", "View"),
    "link_panes": ("Link Panes", "View"),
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
    "toggle_animation": (Qt.Key_P, Qt.ShiftModifier),
    "properties": (Qt.Key_Return, Qt.AltModifier),
    "toggle_visibility": (Qt.Key_H, Qt.ControlModifier),
    "toggle_crop": (Qt.Key_C, Qt.NoModifier),
    "save_crop": (Qt.Key_S, Qt.ControlModifier),
    "compare_1": (Qt.Key_1, Qt.AltModifier),
    "compare_2": (Qt.Key_2, Qt.AltModifier),
    "compare_4": (Qt.Key_4, Qt.AltModifier),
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
    "dup_delete_left": ("Delete Left Image", "Duplicates"),
    "dup_delete_right": ("Delete Right Image", "Duplicates"),
    "dup_keep_both": ("Keep Both", "Duplicates"),
    "dup_keep_group": ("Keep Whole Group", "Duplicates"),
    "dup_skip": ("Skip", "Duplicates"),
    "dup_zoom_in": ("Zoom In", "Duplicates"),
    "dup_zoom_out": ("Zoom Out", "Duplicates"),
    "dup_reset_zoom": ("Reset Zoom", "Duplicates"),
    "dup_toggle_fit": ("Toggle Fit / 1:1", "Duplicates"),
    "dup_swap_layers": ("Swap Overlay Layers", "Duplicates"),
    "dup_link_panes": ("Link Panes", "Duplicates"),
    "dup_overwrite": ("Overwrite Selected Over Other", "Duplicates"),
    "sim_zoom_in": ("Zoom In", "Similar"),
    "sim_zoom_out": ("Zoom Out", "Similar"),
    "sim_reset_zoom": ("Reset Zoom", "Similar"),
    "sim_toggle_fit": ("Toggle Fit to Screen", "Similar"),
}

# --- TEXT CONSTANTS ---

# Supported languages
SUPPORTED_LANGUAGES = {
    "system": "System",
    "en": "English",
    "es": "Español",
    "gl": "Galego"
}

# Default language for configuration
DEFAULT_LANGUAGE = "system"
# Fallback language for translations
FALLBACK_LANGUAGE = "en"

_UI_TEXTS = {
    "en": {
        "READY": "Ready",
        "SEARCH": "Search",
        "SELECT": "Select",
        "ERROR": "Error",
        "FILE_NOT_FOUND": "File not found",
        "WARNING": "Warning",
        "INFO": "Info",
        "LOAD": "Load",
        "SAVE": "Save",
        "CREATE": "Create",
        "CANCEL": "Cancel",
        "ACCEPT": "Accept",
        "OVERWRITE": "Overwrite",
        "WIKIPEDIA_EXISTING_TEXT": "The editor already contains text. "
        "What would you like to do with the Wikipedia content?",
        "WIKIPEDIA_APPEND": "Append",
        "WIKIPEDIA_TITLE": "Wikipedia Article Selector",
        "WIKIPEDIA_SEARCH_PLACEHOLDER": "Enter search query...",
        "WIKIPEDIA_LANGUAGES_PLACEHOLDER": "Languages (e.g., en,es,gl,ja,ko,zh)",
        "WIKIPEDIA_SEARCH": "Search",
        "WIKIPEDIA_LANGUAGE_COLUMN": "Language",
        "WIKIPEDIA_ARTICLE_COLUMN": "Title",
        "WIKIPEDIA_ACCEPT": "Accept",
        "WIKIPEDIA_ERROR_LOADING": "Error loading article summary: {}",
        "WIKIPEDIA_TAG_TOOLTIP": "Search Wikipedia for the current tag",
        "TAG_INFO_TITLE": "Tag Information - {}",
        "TAG_INFO_NEW": "New",
        "TAG_INFO_SAVE": "Save",
        "TAG_INFO_SAVE_AS_TEMPLATE": "Save as template",
        "TAG_INFO_DELETE": "Delete",
        "TAG_INFO_DELETE_TAG": "Delete tag information",
        "TAG_INFO_DELETE_TEMPLATE": "Delete template",
        "TAG_INFO_FIND": "Find",
        "TAG_INFO_EDIT": "Edit",
        "TAG_INFO_WEB_SEARCH": "Web Search",
        "TAG_INFO_TEMPLATE_NAME": "Template name:",
        "TAG_INFO_SELECT_TEMPLATE": "Select a template",
        "TAG_INFO_SELECT_TAG": "Select a tag with information",
        "TAG_INFO_FILTER": "Filter tags...",
        "TAG_INFO_CONFIRM_DELETE_TAG": "Delete information associated with '{}'?",
        "TAG_INFO_CONFIRM_DELETE_TEMPLATE": "Delete template '{}'?",
        "TAG_INFO_CONFIRM_REASSOCIATE": "Replace the information currently associated with '{}'?",
        "TAG_INFO_CONFIRM_OVERWRITE_TEMPLATE": "Overwrite the existing template '{}'?",
        "TAG_INFO_UNSAVED_CHANGES": "There are unsaved changes. Save them before changing the association?",
        "TAG_INFO_CONFIRM_CLOSE": "The tag information has unsaved changes. Save before closing?",
        "TAG_INFO_DISCARD": "Discard",
        "TAG_INFO_SELECT": "Select",
        "TAG_INFO_YES": "Yes",
        "TAG_INFO_NO": "No",
        "TAG_INFO_TEMPLATE_NAME_REQUIRED": "Enter a template name.",
        "TAG_INFO_BROWSER_ERROR": "Could not open the web browser.",
        "TAG_INFO_NO_TEMPLATES": "No templates available",
        "TAG_INFO_NO_MATCHES": "No matching tags",
        "ADD_TAG_TO_QUICK_TAGS": "Add tag to quick tags",
        "REMOVE_TAG_FROM_QUICK_TAGS": "Remove tag from quick tags",
        "QUICK_TAG_ADDED": "Tag '{}' added to quick tags.",
        "QUICK_TAG_REMOVED": "Tag '{}' removed from quick tags.",
        "QUICK_TAG_NOT_FOUND": "Tag '{}' was not in quick tags.",
        "QUICK_TAGS": "Quick Tags",
        "QUICK_TAG_ADD_TAG": "Add tag",
        "RENAME_TAGS_ALL": "Rename tag in all files",
        "RENAME_TAGS_VIEWED": "Rename tag in viewed files only",
        "RENAME_TAG_TITLE": "Rename Tag",
        "RENAME_TAG_LABEL": "Tag path:",
        "RENAME_TAG_ITEMS_COUNT": "Number of elements with this tag: {}",
        "BATCH_REGIONS_TITLE": "Regions",
        "BATCH_REGIONS_SCAN_TITLE": "Scan for persons && pets",
        "BATCH_REGION_LABEL": "Region:",
        "BATCH_FACES": "Faces",
        "BATCH_PETS": "Pets",
        "BATCH_DISPLAYED_ONLY": "Search only in displayed images",
        "BATCH_ITEMS_COUNT": "Number of images to search: {}",
        "BATCH_FORCE_TAG": "Forced tag:",
        "BATCH_PET_TAG_REQUIRED": "A forced tag is required for pets.",
        "BATCH_NO_ENGINE": "No usable detection engine or model is available for this region type.",
        "BATCH_WRITE_ERROR": "Could not save regions for {}.",
        "BATCH_EXIV2_REQUIRED": "The exiv2 library is required to save regions.",
        "BATCH_NO_IMAGES": "There are no images to search.",
        "RENAME_TAG_PERSON_CONFIRM_TEXT": "This partial rename will update {} "
        "person recognition record(s) for '{}' to '{}'. Records outside the "
        "selected files are also affected, which may affect person recognition. "
        "Continue?",
        "EDIT_TAG_INFO": "Edit tag information",
        "COPY": "Copy",
        "DELETE": "Delete",
        "UNKNOWN": "Unknown",
        "MENU_LANGUAGE": "Language",
        "RESTART_REQUIRED_TITLE": "Restart Required",
        "RESTART_REQUIRED_TEXT": "The language has been changed to {language}.\nPlease "
        "restart the application for the changes to take full effect.",
        "SORT_NAME_ASC": "Name ↑",
        "SORT_NAME_DESC": "Name ↓",
        "SORT_DATE_ASC": "Date ↑",
        "SORT_DATE_DESC": "Date ↓",
        "VIEW_MODE_FLAT": "Flat",
        "MENU_VIEW_MODE": "View Mode",
        "FILTERED_COUNT": "Filtered: {}",
        "VIEW_MODE_DAY": "Separate by Day",
        "VIEW_MODE_WEEK": "Separate by Week",
        "MENU_FIND_SIMILAR": "Find similar images",
        "SIMILAR_SEARCH_TITLE": "Similar images to '{}'",
        "SIMILAR_SEARCH_INVALID_SELECTION": "The selected area contains no image.",
        "SIMILAR_SEARCH_ERROR": "Similar image search failed: {}",
        "SIMILAR_SEARCH_PROGRESS": "Searching similar images: {} found...",
        "RESCAN": "Rescan",
        "SIMILAR_SEARCH_VISIBLE_ONLY": "Search only in displayed images",
        "SIMILAR_SEARCH_VISIBLE_ONLY_TOOLTIP": "When checked, the search is "
        "restricted to the images currently shown in the thumbnail grid.",
        "VIEW_MODE_MONTH": "Separate by Month",
        "VIEW_MODE_YEAR": "Separate by Year",
        "VIEW_MODE_RATING": "Separate by Rating",
        "FILTERED_ZERO": "Filtered: 0",
        "VIEW_MODE_FOLDER": "Separate by Folder",
        "LOAD_MORE_TOOLTIP": f"Load {APP_CONFIG.get('scan_batch_size', 64)} images "
        "more (Ctrl+D)",
        "LOAD_ALL_TOOLTIP": "Load all images (Ctrl+Shift+D)",
        "LOAD_ALL_TOOLTIP_ALT": "Cancel loading all images (Ctrl+Shift+D)",
        "CONFIRM_LOAD_ALL_TITLE": "Confirm load",
        "CONFIRM_LOAD_ALL_TEXT": "Are you sure you want to load {} images left?",
        "DONE_SCAN": "Done: {} images",
        "GROUP_BY_WEEK_FORMAT": "{year} - Week {week}",
        "GROUP_HEADER_FORMAT": "{group_name} - {count} images",
        "GROUP_HEADER_FORMAT_SINGULAR": "{group_name} - 1 image",
        "MONTH_NAMES": (
            "January", "February", "March", "April", "May", "June",
            "July", "August", "September", "October", "November", "December",
        ),
        "GROUP_BY_RATING_FORMAT": "{stars} Stars",
        "VIEW_MODE_TAGS_PERSON": "Separate by Person",
        "VIEW_MODE_TAGS_PET": "Separate by Pet",
        "VIEW_MODE_TAGS_BODY": "Separate by Body",
        "VIEW_MODE_TAGS_OBJECT": "Separate by Object",
        "VIEW_MODE_TAGS_LANDMARK": "Separate by Landmark",
        "GROUP_BY_TAG_UNCLASSIFIED": "Unclassified",
        "SETTINGS_REGION_TAGS_DUPLICATE_TITLE": "Duplicated root tag",
        "SETTINGS_REGION_TAGS_DUPLICATE_TEXT": "The root tag '{tag}' is set in both {first} and {second}. "
        "A root tag can only belong to one region type.",
        "LOADING_SCAN": "Loading... {} / {}",
        "SHUTTING_DOWN": "Shutting down...",
        "LOADED_PARTIAL": "Loaded {} / {}",
        "HIGH_RES_GENERATED": "High-res thumbnails generated.",
        "SCANNING_DIRS": "Scanning directories...",
        "SELECT_IMAGE_TITLE": "Select Image",
        "VIEWER_TITLE_PAUSED": " [Paused]",
        "IMAGE_NOT_IN_VIEW": "Image '{}' not in current view.",
        "VIEWER_TITLE_SLIDESHOW": " [Slideshow]",
        "RENAME_VIEWER_TITLE": "Rename File",
        "RENAME_VIEWER_TEXT": "New name for '{}':",
        "RENAME_VIEWER_ERROR_EXISTS": "File '{}' already exists.",
        "RENAME_VIEWER_ERROR_SYSTEM": "System Error",
        "RENAME_VIEWER_ERROR_TEXT": "Could not rename file: {}",
        "ADD_FACE_TITLE": "Add Face",
        "ADD_PET_TITLE": "Add Pet",
        "ADD_BODY_TITLE": "Add Body",
        "ADD_OBJECT_TITLE": "Add Object",
        "ADD_LANDMARK_TITLE": "Add Landmark",
        "ADD_FACE_LABEL": "Name:",
        "ADD_PET_LABEL": "Name:",
        "ADD_BODY_LABEL": "Name:",
        "ADD_OBJECT_LABEL": "Name:",
        "ADD_LANDMARK_LABEL": "Name:",
        "NEXT_AREA": "Next region: {}",
        "DELETE_AREA_TITLE": "Delete region",
        "REMOVE_PERSON_RECOGNITION_DATA": "Delete person recognition data",
        "PERSON_RECOGNITION_TITLE": "Person recognition",
        "PERSON_RECOGNITION_DATA_REMOVED": "Person recognition data deleted.",
        "PERSON_RECOGNITION_DATA_NOT_FOUND":
        "No person recognition data was found for this region.",
        "CREATE_TAG_TITLE": "Create Tag",
        "CREATE_TAG_TEXT": "The tag for '{}' does not exist. Do you want to create a "
        "new one?",
        "NEW_PERSON_TAG_TITLE": "New Person Tag",
        "NEW_PERSON_TAG_TEXT": "Enter the full path for the tag:",
        "NEW_PET_TAG_TITLE": "New Pet Tag",
        "NEW_PET_TAG_TEXT": "Enter the full path for the tag:",
        "NEW_BODY_TAG_TITLE": "New Body Tag",
        "NEW_BODY_TAG_TEXT": "Enter the full path for the tag:",
        "NEW_OBJECT_TAG_TITLE": "New Object Tag",
        "NEW_OBJECT_TAG_TEXT": "Enter the full path for the tag:",
        "NEW_LANDMARK_TAG_TITLE": "New Landmark Tag",
        "NEW_LANDMARK_TAG_TEXT": "Enter the full path for the tag:",
        "SELECT_TAG_TITLE": "Select Tag",
        "SELECT_TAG_TEXT": "Multiple tags found for '{}'. Please select the correct "
        "one:",
        "FACE_NAME_TOOLTIP": "Type a name or select from history.",
        "CLEAR_TEXT_TOOLTIP": "Clear text field",
        "RENAME_REGION": "Rename",
        "RENAME_REGION_TITLE": "Rename region",
        "RENAME_REGION_TOOLTIP": "Edit region name",
        "RENAME_LAYOUT": "Rename ",
        "RENAME_LAYOUT_TOOLTIP": "Edit layout name",
        "SHOW_FACES": "Show Faces && other regions",
        "DETECT_FACES": "Detect Face",
        "DETECT_PETS": "Detect Pets",
        "DETECT_BODIES": "Detect Bodies",
        "NO_FACE_LIBS": "No face detection libraries found. Install 'mediapipe' or "
        "'face_recognition'.",
        "THUMBNAIL_NO_NAME": "No name",
        "THUMBNAIL_NO_TAGS": "No tags",
        "MENU_ABOUT": "About",
        "MENU_ABOUT_TITLE": "About {}",
        "MENU_ABOUT_TEXT": "<b>{0}</b> v{1}<br><br>A not-so-simple image viewer and "
        "manager for KDE with Baloo support.<br><br>Vibe coded by {2} (the AI did the "
        "typing), but mostly thanks to the work of the good people at KDE and Qt.",
        "MENU_CACHE": "Cache",
        "MENU_CACHE_MAINTENANCE": "Cache Maintenance",
        "MENU_CLEAR_CACHE": "Clear cache ({} items, {:.1f} MB, {:.1f} MB on disk)",
        "MENU_CLEAN_CACHE": "Clean up invalid cache entries",
        "MENU_CLEAN_METADATA_CACHE": "Clean up stale metadata cache",
        "MENU_CLEAN_DIRECTORY_CACHE": "Clean up stale directory cache",
        "MENU_SHOW_TAGS": "Show Tags",
        "MENU_SHOW_INFO": "Show Information",
        "MENU_SHOW_BOOKMARKS": "Show Bookmarks",
        "METADATA_TAB": "Metadata",
        "BROWSE_TAB": "Browse",
        "BOOKMARKS_TAB": "Bookmarks",
        "BOOKMARKS_SEARCH_PLACEHOLDER": "Search bookmarks...",
        "BOOKMARKS_TABLE_HEADER": ["Comment", "Query", "Shortcut", "Group", "Sort"],
        "ADD_BOOKMARK": "Add Bookmark",
        "OVERWRITE_BOOKMARK": "Overwrite Bookmark",
        "LOAD_BOOKMARK": "Load Bookmark",
        "LOAD_BOOKMARK_TOOLTIP": "Load bookmark",
        "EDIT_BOOKMARK": "Edit Bookmark",
        "BOOKMARK_SHORTCUTS_KEY": "Bookmark Shortcut",
        "BOOKMARK_SHORTCUTS_KEY_TOOLTIP": "Assign a shortcut to this bookmark",
        "DELETE_BOOKMARK": "Delete Bookmark",
        "DELETE_BOOKMARK_TOOLTIP": "Delete bookmark",
        "MOVE_BOOKMARK_UP": "Move Bookmark Up",
        "MOVE_BOOKMARK_DOWN": "Move Bookmark Down",
        "MOVE_BOOKMARK_UP_TOOLTIP": "Move bookmark up",
        "MOVE_BOOKMARK_DOWN_TOOLTIP": "Move bookmark down",
        "ADD_BOOKMARK_TOOLTIP": "Add current search to bookmarks",
        "OVERWRITE_BOOKMARK_TOOLTIP": "Overwrite bookmark with current search",
        "EDIT_BOOKMARK_TOOLTIP": "Edit bookmark comment, query, group and sort",
        "EDIT_BOOKMARK_TITLE": "Edit Bookmark",
        "BOOKMARK_COMMENT_LABEL": "Comment:",
        "BOOKMARK_QUERY_LABEL": "Query:",
        "BOOKMARK_GROUP_LABEL": "Group:",
        "BOOKMARK_SORT_LABEL": "Sort:",
        "BOOKMARK_UNCHANGED": "(Keep current)",
        "EDIT_COMMENT_TITLE": "Edit Comment",
        "EDIT_COMMENT_TEXT": "Comment for '{}':",
        "EDIT_SHORTCUT_TITLE": "Assign Shortcut",
        "EDIT_SHORTCUT_TEXT": "Press keys for '{}':",
        "MOVE_UP": "Move Up",
        "MOVE_DOWN": "Move Down",
        "MENU_SHOW_FILTER": "Show Filter",
        "MENU_SHOW_LAYOUTS": "Show Layouts",
        "MENU_SHOW_HISTORY": "Show History",
        "MENU_SHOW_MAPS": "Show Maps",
        "MENU_SETTINGS": "Settings",
        "SETTINGS_GROUP_DUPLICATES": "Duplicates",
        "MENU_DUPLICATES": "Duplicates",
        "MENU_DETECT_CURRENT_SEARCH": "Current search detection",
        "MENU_DETECT_ALL": "All files detection",
        "MENU_FORCE_FULL_ALL_ANALYSIS": "All files detection ignoring cache",
        "MENU_FORCE_FULL_ANALYSIS": "Current search detection ignoring cache",
        "MENU_REVIEW_IGNORED": "Review ignored pairs",
        "MENU_HASHES_MAINTENANCE": "Hashes maintenance",
        "MENU_CLEAN_UP_HASHES": "Clean up",
        "MENU_REPAIR_DATABASE": "Repair index",
        "MENU_CLEAR_EXCEPTIONS": "Delete all ignored pairs",
        "CONFIRM_CLEAR_EXCEPTIONS_TITLE": "Confirm delete ignored pairs",
        "CONFIRM_CLEAR_EXCEPTIONS_TEXT": "Are you sure you want to clear all "
        "ignored duplicate pairs? They will be detected again in the next scan.",
        "REPAIRING_DATABASE": "Repairing duplicate index...",
        "MENU_CLEAR_HASHES": "Clear hashes ({} items, {:.1f} MB on disk)",
        "CONFIRM_CLEAR_HASHES_TITLE": "Confirm Clear Hashes",
        "CONFIRM_CLEAR_HASHES_TEXT": "Are you sure you want to permanently delete "
        "the entire hash database?",
        "CONFIRM_CLEAR_HASHES_INFO": "This will remove all calculated image hashes. "
        "They will be recalculated as you detect duplicates, which may be slow. This "
        "action cannot be undone.",
        "SETTINGS_DUPLICATE_METHOD_LABEL": "Method:",
        "SETTINGS_DUPLICATE_METHOD_TOOLTIP": "Select the method for duplicate "
        "detection.",
        "METHOD_HISTOGRAM_HASHING": "Histogram + Hashing",
        "METHOD_RESNET": "ResNet (AI Based)",
        "SETTINGS_DUPLICATE_TRANSITIVE_IGNORE_LABEL": "Deduce ignored pairs",
        "SETTINGS_DUPLICATE_TRANSITIVE_IGNORE_TOOLTIP": "When A-B and B-C are kept, also "
        "ignore A-C unless it is more similar than them or an exact duplicate.",
        "SETTINGS_DUPLICATE_CONFIRM_DELETE_LABEL": "Confirm before deleting duplicates",
        "SETTINGS_DUPLICATE_WHITELIST_LABEL": "Whitelist (folders to include):",
        "SETTINGS_DUPLICATE_WHITELIST_TOOLTIP": "Comma-separated paths of folders to "
        "scan when using 'Detect all'.",
        "SETTINGS_DUPLICATE_BLACKLIST_LABEL": "Blacklist (folders to exclude):",
        "SETTINGS_DUPLICATE_BLACKLIST_TOOLTIP": "Comma-separated paths of folders to "
        "ignore during 'Detect all' scans.",
        "SETTINGS_DUPLICATE_SCAN_COUNT_LABEL": "Images found for 'Detect all': {}",
        "SETTINGS_DEFAULT_DELETE_TO_TRASH_LABEL": "Delete key sends to trash by "
        "default",
        "SETTINGS_DEFAULT_DELETE_TO_TRASH_TOOLTIP": "If checked, pressing the Delete "
        "key will move files to trash. If unchecked, it will permanently delete them.",
        "SETTINGS_DUPLICATE_CONFIRM_DELETE_TOOLTIP": "Show a confirmation dialog "
        "before moving a duplicate image to the trash.",
        "SETTINGS_DUPLICATE_THRESHOLD_LABEL": "Duplicates Similarity Threshold:",
        "SETTINGS_DUPLICATE_THRESHOLD_TOOLTIP": "Set the duplicates similarity threshold "
        "(50-100%). Higher values mean images must be more similar to be considered "
        "duplicates.",
        "CONFIRM_DUPLICATE_THRESHOLD_TITLE": "Confirm Similarity Threshold Change",
        "CONFIRM_DUPLICATE_THRESHOLD_TEXT": "Changing the duplicates similarity threshold "
        "will delete existing search caches when configuration is saved.\n\nDo you want to continue?",
        "SETTINGS_SIMILAR_THRESHOLD_LABEL": "Similarity Threshold:",
        "SETTINGS_SIMILAR_THRESHOLD_TOOLTIP": "Set the similarity threshold "
        "(40-100%). Higher values mean images must be more similar to be considered "
        "similar images.",
        "SETTINGS_DUPLICATE_AI_ENABLED_LABEL": "Use AI similarity (FAISS/MediaPipe) "
        "for duplicate detection",
        "SETTINGS_DUPLICATE_AI_THRESHOLD_LABEL": "AI similarity threshold:",
        "SETTINGS_DUPLICATE_AI_THRESHOLD_TOOLTIP": "Set the AI similarity threshold "
        "(70-100%) used by duplicate detection. Higher values report fewer, more "
        "confident similar images. This value is independent of the hash threshold.",
        "SETTINGS_DUPLICATE_AI_MISSING_LIBS": "The 'faiss' and 'mediapipe' libraries "
        "are required for AI similarity detection but were not found. "
        "This feature is disabled.",
        "SETTINGS_DUPLICATE_MISSING_LIBS": "The 'imagehash' library is required for "
        "duplicate detection but was not found. This feature is disabled.",
        "MENU_DETECT_DUPLICATES": "Detect Duplicates",
        "DUPLICATE_WHITELIST_EMPTY": "Whitelist is empty. Please configure it "
        "in Settings.",
        "DUPLICATE_DETECTION_TITLE": "Duplicate Detection",
        "DUPLICATE_ALREADY_RUNNING": "Duplicate detection is already in progress.",
        "DUPLICATE_NO_IMAGES": "No images loaded to detect duplicates.",
        "DUPLICATE_STARTING": "Starting duplicate detection...",
        "DUPLICATE_PROGRESS": "Duplicate detection: {message} ({current}/{total})",
        "DUPLICATE_NONE_FOUND": "No duplicates found.",
        "DUPLICATE_FOUND_TITLE": "Duplicates Found",
        "DUPLICATE_FOUND_MSG": "The following duplicates were found:\n",
        "DUPLICATE_FOUND_MORE": "... and {count} more.",
        "DUPLICATE_FINISHED": "Duplicate detection finished.",
        "DUPLICATE_MSG_HASHING": "Hashing {filename}",
        "DUPLICATE_MSG_CHECKING": "Checking {filename}",
        "DUPLICATE_MSG_ANALYZING": "Analyzing {filename}",
        "DUPLICATE_MSG_LOADING_PENDING": "Loading pending duplicates: {filename}",
        "DUPLICATE_CACHE_ERROR": "Duplicate detection cache error: {error}",
        "DUPLICATE_IGNORE_ERROR": "Could not save the ignored pair. Check that both files are accessible.",
        "DUPLICATE_MANAGER_TITLE": "Manage Duplicate Images",
        "DUPLICATE_DELETE_LEFT": "Trash Left",
        "DUPLICATE_DELETE_RIGHT": "Trash Right",
        "CONFIRM_TRASH_TITLE": "Move to Trash",
        "CONFIRM_TRASH_TEXT": "Do you want to move this image to the trash?",
        "DUPLICATE_KEEP_BOTH": "Keep Both (Ignore)",
        "DUPLICATE_KEEP_BOTH_TOOLTIP": "Keep Both (Ignore). Ctrl+click: ignore every "
        "listed pair. Shift+click: undo the last ignore",
        "DUPLICATE_KEEP_GROUP": "Keep Group",
        "DUPLICATE_KEEP_GROUP_TOOLTIP": "Keep every image of the current group (ignore all "
        "its pairs). Shift+click on Keep Both undoes it",
        "DUPLICATE_COL_GROUP": "Group",
        "DUPLICATE_GROUP_TOOLTIP": "Group {group}: {files} images, {pairs} pairs",
        "DUPLICATE_INFERRED_IGNORES": "{count} more pairs ignored by deduction",
        "DUPLICATE_UNDO_IGNORE_NOTHING": "There is no ignore action to undo.",
        "DUPLICATE_UNDO_IGNORE_MISSING": "Some pairs could not be restored because one "
        "of their files no longer exists.",
        "DUPLICATE_SKIP": "Skip",
        "DUPLICATE_REMOVE_IGNORED": "Remove from ignored",
        "DUPLICATE_INFO_FORMAT": "{size} - {width}x{height}",
        "DUPLICATE_TAB_SIDE_BY_SIDE": "Side by Side",
        "DUPLICATE_TAB_OVERLAY": "Overlay",
        "DUPLICATE_OVERLAY_TOGGLE": "Toggle",
        "DUPLICATE_OVERLAY_SPLIT": "Split",
        "DUPLICATE_OVERLAY_DIFFERENCE": "Difference",
        "DUPLICATE_OVERLAY_OPACITY": "Opacity",
        "DUPLICATE_OVERLAY_OPACITY_LABEL": "Top layer opacity: {value}%",
        "DUPLICATE_OVERLAY_RESET": "Reset View / Alignment",
        "DUPLICATE_OVERLAY_RESET_TOOLTIP": "Reset zoom and position of the top layer",
        "DUPLICATE_OVERLAY_RESET_SPLIT_TOOLTIP": "Reset zoom/position and center the splitter",
        "DUPLICATE_OVERLAY_RESET_OPACITY_TOOLTIP": "Reset zoom/position and set opacity to 50%",
        "DUPLICATE_OVERLAY_SWAP": "Swap Layers",
        "DUPLICATE_OVERLAY_SWAP_TOOLTIP": "Swap which image acts as top and bottom layer",
        "DUPLICATE_OVERLAY_MOUSE_HINT": "Wheel/drag: both layers · Shift: top layer only · "
        "Ctrl: bottom layer only · Double click: fit / 1:1",
        "DUPLICATE_OVERWRITE": "Overwrite",
        "DUPLICATE_OVERWRITE_TOOLTIP": "Rename the selected image to the name of the other "
        "one, replacing it",
        "DUPLICATE_OVERWRITE_CONFIRM_TITLE": "Confirm overwrite",
        "DUPLICATE_OVERWRITE_CONFIRM_TEXT": "The image:\n{source}\nwill be renamed to:\n"
        "{target}\nreplacing the existing file, which will be moved to the trash first.\n\n"
        "Continue?",
        "DUPLICATE_OVERWRITE_CONFIRM_EXT_NOTE": "Note: the extensions differ. The final file "
        "will be:\n{final}",
        "DUPLICATE_OVERWRITE_NO_SELECTION": "Both images must exist to overwrite.",
        "DUPLICATE_OVERWRITE_ERROR": "Could not overwrite the image: {error}",
        "DUPLICATE_OVERLAY_TOP_LEGEND": "Top: {name}",
        "DUPLICATE_OVERLAY_BOTTOM_LEGEND": "Bottom: {name}",
        "DUPLICATE_OVERLAY_FIT_1_1": "Fit 1:1",
        "DUPLICATE_LINK_PANES_TOOLTIP": "Synchronize zoom and scroll (Side by Side only)",
        "DUPLICATE_SIZE_LABEL": "Size: {size}",
        "DUPLICATE_RESOLUTION_LABEL": "Resolution: {width}x{height}",
        "VIEWER_MENU_LINK_PANES": "Link Panes",
        "DUPLICATE_OPEN_COMPARISON": "Open Comparison",
        "DUPLICATE_LIST_HEADER": "Duplicate Pairs",
        "DUPLICATE_COL_TYPE": "Type",
        "DUPLICATE_COL_HASH": "Hash %",
        "DUPLICATE_COL_AI": "AI %",
        "DUPLICATE_TYPE_BOTH": "Both",
        "DUPLICATE_TYPE_HASH": "Duplicate",
        "DUPLICATE_TYPE_AI": "Similar",
        "DUPLICATE_TYPE_MISSING": "—",
        "DUPLICATE_FILTER_ALL": "Show all",
        "DUPLICATE_FILTER_DUPLICATES": "Duplicates only",
        "DUPLICATE_FILTER_SIMILAR": "Similar only",
        "DUPLICATE_FILTER_BOTH": "Confirmed by both",
        "DUPLICATE_MSG_AI_EMBEDDING": "Generating AI vectors {current}/{total}",
        "DUPLICATE_MSG_AI_SEARCH": "Searching similar images...",
        "DUPLICATE_AI_OVERWRITE_DISABLED_TOOLTIP": "Overwrite is only available for "
        "duplicates (hash % is present). Similar images may differ.",
        "IGNORED_DATE": "Ignored Date",
        "SETTINGS_GROUP_SCANNER": "Scanner",
        "SETTINGS_GROUP_AREAS": "Regions",
        "SETTINGS_GROUP_THUMBNAILS": "Thumbnails",
        "SETTINGS_GROUP_VIEWER": "Image Viewer",
        "SETTINGS_GROUP_TAGS": "Tags",
        "SETTINGS_VISIBLE_TAGS_TAB": "Visible tags",
        "SETTINGS_VISIBLE_TAGS_DESCRIPTION": "Use one regular expression per line. "
        "Whitelist matches are required when configured; blacklist matches always "
        "exclude. Matching is done against the full hierarchical tag path. Hiding a "
        "parent also hides its descendants. Used Tags are never filtered.",
        "SETTINGS_VISIBLE_TAGS_WHITELIST_LABEL": "Whitelist (include matches):",
        "SETTINGS_VISIBLE_TAGS_BLACKLIST_LABEL": "Blacklist (exclude matches):",
        "SETTINGS_VISIBLE_TAGS_WHITELIST_TOOLTIP": "Leave empty to include all tags. "
        "Enter one regular expression per line.",
        "SETTINGS_VISIBLE_TAGS_BLACKLIST_TOOLTIP": "Leave empty to exclude no tags. "
        "Enter one regular expression per line.",
        "SETTINGS_VISIBLE_TAGS_INVALID_TITLE": "Invalid regular expression",
        "SETTINGS_VISIBLE_TAGS_INVALID_TEXT": "Invalid regular expression '{}':\n{}",
        "SETTINGS_PERSON_TAGS_LABEL": "Person tags:",
        "SETTINGS_FACE_ENGINE_LABEL": "Face Detection Engine:",
        "SETTINGS_FACE_COLOR_LABEL": "Face box color:",
        "SETTINGS_MRU_TAGS_COUNT_LABEL": "Max MRU tags:",
        "SETTINGS_PET_TAGS_LABEL": "Pet tags:",
        "SETTINGS_PET_ENGINE_LABEL": "Pet Detection Engine:",
        "SETTINGS_PET_COLOR_LABEL": "Pet box color:",
        "SETTINGS_PET_HISTORY_COUNT_LABEL": "Max pet history:",
        "SETTINGS_PET_TAGS_TOOLTIP": "Root tags for pets, "
        "separated by commas. Top-level tags only, without '/'.",
        "SETTINGS_PET_ENGINE_TOOLTIP": "Library used for pet detection.",
        "SETTINGS_PET_COLOR_TOOLTIP": "Color of the bounding box drawn around "
        "detected pets.",
        "SETTINGS_PET_HISTORY_TOOLTIP": "Maximum number of recently used pet names "
        "to remember.",
        "TYPE_FACE": "Face",
        "TYPE_PET": "Pet",
        "TYPE_BODY": "Body",
        "TYPE_OBJECT": "Object",
        "TYPE_LANDMARK": "Landmark",
        "SETTINGS_BODY_TAGS_LABEL": "Body tags:",
        "SETTINGS_BODY_ENGINE_LABEL": "Body Detection Engine:",
        "SETTINGS_BODY_COLOR_LABEL": "Body box color:",
        "SETTINGS_BODY_HISTORY_COUNT_LABEL": "Max body history:",
        "SETTINGS_BODY_TAGS_TOOLTIP": "Root tags for bodies, "
        "separated by commas. Top-level tags only, without '/'.",
        "SETTINGS_BODY_ENGINE_TOOLTIP": "Library used for body detection.",
        "SETTINGS_BODY_COLOR_TOOLTIP": "Color of the bounding box drawn around "
        "detected bodies.",
        "SETTINGS_BODY_HISTORY_TOOLTIP": "Maximum number of recently used body names "
        "to remember.",
        "SETTINGS_OBJECT_TAGS_LABEL": "Object tags:",
        "SETTINGS_OBJECT_ENGINE_LABEL": "Object Detection Engine:",
        "SETTINGS_OBJECT_COLOR_LABEL": "Object box color:",
        "SETTINGS_OBJECT_HISTORY_COUNT_LABEL": "Max object history:",
        "SETTINGS_OBJECT_TAGS_TOOLTIP": "Root tags for objects, "
        "separated by commas. Top-level tags only, without '/'.",
        "SETTINGS_OBJECT_ENGINE_TOOLTIP": "Library used for object detection.",
        "SETTINGS_OBJECT_COLOR_TOOLTIP": "Color of the bounding box drawn around "
        "objects.",
        "SETTINGS_OBJECT_HISTORY_TOOLTIP": "Maximum number of recently used object "
        "names to remember.",
        "SETTINGS_LANDMARK_TAGS_LABEL": "Landmark tags:",
        "SETTINGS_LANDMARK_ENGINE_LABEL": "Landmark Detection Engine:",
        "SETTINGS_LANDMARK_COLOR_LABEL": "Landmark box color:",
        "SETTINGS_LANDMARK_HISTORY_COUNT_LABEL": "Max landmark history:",
        "SETTINGS_LANDMARK_TAGS_TOOLTIP": "Root tags for landmarks, "
        "separated by commas. Top-level tags only, without '/'.",
        "SETTINGS_LANDMARK_ENGINE_TOOLTIP": "Library used for landmark detection.",
        "SETTINGS_LANDMARK_COLOR_TOOLTIP": "Color of the bounding box drawn around "
        "landmarks.",
        "SETTINGS_LANDMARK_HISTORY_TOOLTIP": "Maximum number of recently used "
        "landmark names to remember.",
        "SETTINGS_PATH_NOT_FOUND_WARNING": "Warning: Path not found or is not "
        "a directory: {}",
        "SETTINGS_USE_LAST_NAME_LABEL": "Use last name by default",
        "SETTINGS_USE_LAST_NAME_TOOLTIP": "Automatically fill the assignment window "
        "with the last used name.",
        "SETTINGS_PERSON_RECOGNITION_ENABLE_LABEL": "Enable person recognition",
        "SETTINGS_UNRECOGNIZED_PERSON_TAG_LABEL": "Unrecognized person tag:",
        "SETTINGS_UNRECOGNIZED_PERSON_ACTION_LABEL": "Unrecognized person action:",
        "SETTINGS_UNRECOGNIZED_ACTION_ASK": "Ask for name",
        "SETTINGS_UNRECOGNIZED_ACTION_ASSIGN": "Assign unrecognized tag",

        "SETTINGS_REGIONS_RESET_TO_FACE_LABEL": "Reset to 'Face' after selection",
        "SETTINGS_REGIONS_RESET_TO_FACE_TOOLTIP": "Automatically switch back to 'Face' "
        "mode after adding a different region type (Pet, Body, etc.).",
        "SETTINGS_FACE_HISTORY_COUNT_LABEL": "Max face history:",
        "SETTINGS_THUMBS_REFRESH_LABEL": "Thumbs refresh interval (ms):",
        "MENU_VIEWER_SETTINGS": "Viewer Settings",
        "SETTINGS_THUMBS_BG_COLOR_LABEL": "Thumbnails background color:",
        "SETTINGS_THUMBS_FILENAME_COLOR_LABEL": "Thumbnails filename color:",
        "SETTINGS_THUMBS_TAGS_COLOR_LABEL": "Thumbnails tags color:",
        "SETTINGS_THUMBS_RATING_COLOR_LABEL": "Thumbnails rating color:",
        "SETTINGS_THUMBS_FILENAME_FONT_SIZE_LABEL": "Thumbnails filename font size:",
        "SETTINGS_THUMBS_TAGS_FONT_SIZE_LABEL": "Thumbnails tags font size:",
        "SETTINGS_SCAN_THREADS_LABEL": "Generation threads:",
        "SETTINGS_SCAN_THREADS_TOOLTIP": "Maximum number of simultaneous threads to "
        "generate thumbnails.",
        "SETTINGS_SCAN_MAX_LEVEL_LABEL": "Scan Max Level:",
        "SETTINGS_SCAN_BATCH_SIZE_LABEL": "Scan Batch Size:",
        "SETTINGS_SCANNER_SEARCH_ENGINE_LABEL": "File search engine:",
        "SETTINGS_SCANNER_SEARCH_ENGINE_TOOLTIP": "Engine to use for finding files. "
        "'Bagheera' uses BagheeraSearch library. 'Baloo' uses 'baloosearch' command.",
        "SETTINGS_SCAN_MAX_LEVEL_TOOLTIP": "Maximum directory depth to scan "
        "recursively.",
        "SETTINGS_SCAN_BATCH_SIZE_TOOLTIP": "Number of images to load in each batch.",
        "SETTINGS_SCAN_HIDDEN_DIRS_LABEL": "Scan hidden directories",
        "SETTINGS_SCAN_HIDDEN_DIRS_TOOLTIP": "If enabled, directories whose name starts "
        "with '.' will be entered and shown during scanning.",
        "SETTINGS_SCAN_HIDDEN_FILES_LABEL": "Scan hidden files",
        "SETTINGS_SCAN_HIDDEN_FILES_TOOLTIP": "If enabled, files whose name starts with "
        "'.' will be included in the scan results.",
        "SETTINGS_PERSON_TAGS_TOOLTIP": "Root tags for people, "
        "separated by commas. Top-level tags only, without '/'.",
        "SETTINGS_FACE_ENGINE_TOOLTIP": "Library used for face detection (MediaPipe "
        "recommended).",
        "SETTINGS_FACE_COLOR_TOOLTIP": "Color of the bounding box drawn around "
        "detected faces.",
        "SETTINGS_MRU_TAGS_TOOLTIP": "Maximum number of recently used tags to "
        "remember.",
        "SETTINGS_FACE_HISTORY_TOOLTIP": "Maximum number of recently used face names "
        "to remember.",
        "SETTINGS_THUMBS_REFRESH_TOOLTIP": "Delay in milliseconds before refreshing "
        "thumbnails after resizing.",
        "SETTINGS_THUMBS_BG_COLOR_TOOLTIP": "Background color of the thumbnail grid "
        "view.",
        "SETTINGS_THUMBS_FILENAME_COLOR_TOOLTIP": "Font color for filenames in "
        "thumbnails.",
        "SETTINGS_THUMBS_TAGS_COLOR_TOOLTIP": "Font color for tags in thumbnails.",
        "SETTINGS_THUMBS_RATING_COLOR_TOOLTIP": "Color for rating stars in thumbnails.",
        "SETTINGS_THUMBS_FILENAME_FONT_SIZE_TOOLTIP": "Font size for filenames in "
        "thumbnails.",
        "SETTINGS_THUMBS_TAGS_FONT_SIZE_TOOLTIP": "Font size for tags in thumbnails.",
        "SEARCH_ENGINE_NATIVE": "Bagheera",
        "SEARCH_ENGINE_BALOO": "Baloo",
        "SETTINGS_VIEWER_WHEEL_SPEED_LABEL": "Viewer mouse wheel speed:",
        "SETTINGS_THUMBS_FILENAME_LINES_LABEL": "Filename lines:",
        "SETTINGS_THUMBS_FILENAME_LINES_TOOLTIP": "Number of lines for the filename "
        "text under the thumbnail.",
        "SETTINGS_THUMBS_FOLDER_NAME_LINES_LABEL": "Folder name lines:",
        "SETTINGS_THUMBS_FOLDER_NAME_LINES_TOOLTIP": "Number of lines for the "
        "folder name under the folder thumbnails.",
        "SETTINGS_THUMBS_TAGS_LINES_LABEL": "Tag lines:",
        "SETTINGS_THUMBS_TOOLTIP_BG_COLOR_LABEL": "Tooltip background color:",
        "SETTINGS_THUMBS_TOOLTIP_FG_COLOR_LABEL": "Tooltip text color:",
        "SETTINGS_THUMBS_TOOLTIP_FG_COLOR_TOOLTIP": "Text color for tooltips on "
        "thumbnails.",
        "SETTINGS_THUMBS_TOOLTIP_BG_COLOR_TOOLTIP": "Background color for tooltips on "
        "thumbnails.",
        "SETTINGS_THUMBS_TAGS_LINES_TOOLTIP": "Number of lines for the tags text under "
        "the thumbnail.",
        "SETTINGS_THUMBS_SHOW_FILENAME_LABEL": "Show filename",
        "SETTINGS_THUMBS_SHOW_RATING_LABEL": "Show rating",
        "SETTINGS_THUMBS_SHOW_TAGS_LABEL": "Show tags",
        "SETTINGS_THUMBS_SHOW_TIMELINE_LABEL": "Show grouping timeline",
        "SETTINGS_THUMBS_SHOW_TIMELINE_TOOLTIP": "Show or hide the thumbnail grouping "
        "timeline.",
        "SETTINGS_THUMBS_SHOW_FILENAME_TOOLTIP": "Show or hide the filename under the "
        "thumbnail.",
        "SETTINGS_THUMBS_SHOW_RATING_TOOLTIP": "Show or hide the rating stars under "
        "the thumbnail.",
        "SETTINGS_THUMBS_SHOW_TAGS_TOOLTIP": "Show or hide the tags under the "
        "thumbnail.",
        "SETTINGS_VIEWER_WHEEL_SPEED_TOOLTIP": "Adjusts how fast scrolling the mouse "
        "wheel changes images in the viewer.",
        "SETTINGS_VIEWER_AUTO_RESIZE_LABEL": "Auto resize window on zoom",
        "SETTINGS_VIEWER_AUTO_RESIZE_TOOLTIP": "Automatically resize the window when "
        "zooming or changing images, fitting to the content.",
        "SETTINGS_DOWNLOAD_MEDIAPIPE_MODEL": "Download Model",
        "SETTINGS_DOWNLOAD_MEDIAPIPE_MODEL_TOOLTIP": "Download the required model file "
        "for MediaPipe face detection.",
        "MEDIAPIPE_DOWNLOADING_TITLE": "Downloading Model",
        "MEDIAPIPE_DOWNLOADING_TEXT": "Downloading MediaPipe face detection model...",
        "MEDIAPIPE_DOWNLOAD_SUCCESS_TITLE": "Download Complete",
        "MEDIAPIPE_DOWNLOAD_SUCCESS_TEXT": "The MediaPipe model has been downloaded "
        "successfully.",
        "MEDIAPIPE_DOWNLOAD_ERROR_TITLE": "Download Error",
        "MEDIAPIPE_DOWNLOAD_ERROR_TEXT": "Failed to download the MediaPipe model: {}",
        "MENU_FILMSTRIP_POSITION": "Filmstrip Position",
        "FILMSTRIP_BOTTOM": "Bottom",
        "VIEWER_MENU_COMPARE": "Comparison Mode",
        "FILMSTRIP_LEFT": "Left",
        "FILMSTRIP_TOP": "Top",
        "FILMSTRIP_RIGHT": "Right",
        "FILMSTRIP_POS_CHANGED_INFO": "The new filmstrip position will be applied to "
        "newly opened viewers.",
        "MENU_SHOW_SHORTCUTS": "Configure Keyboard Shortcuts...",
        "VIEWER_MENU_ZOOM": "Zoom",
        "SAVE_CROP_TITLE": "Save Cropped Image",
        "COMPARE_LINKED": " [Linked]",
        "COMPARE_UNLINKED": " [Unlinked]",
        "CROP_INDICATOR": " [CROP]",
        "OPEN_WITH_OTHER": "Open with other application...",
        "COLLAPSE_EXPAND_GROUP": "Collapse/Expand Group",
        "PREVIOUS_GROUP": "Previous group",
        "NEXT_GROUP": "Next group",
        "SEARCH_PREVIOUS": "Previous search",
        "SEARCH_NEXT": "Next search",
        "SEARCH_REFRESH": "Refresh current search",
        "MENU_TOGGLE_MAIN_WINDOW": "Show/Hide Main Window",
        "LOADING_DATA": "Loading data...",
        "SETTINGS_PLACEHOLDER_TAGS": "tag1, tag2, tag3/subtag",
        "SETTINGS_PLACEHOLDER_ROOT_TAGS": "tag1, tag2",
        "THUMBNAILS_GENERATE_PROGRESS": "Generating {}px thumbnails: {}/{}",
        "THUMBNAILS_REGENERATE_PROGRESS": "Regenerating thumbnail: {}/{}",
        "SHORTCUTS_TITLE": "Keyboard Shortcuts",
        "SHORTCUTS_ACTION": "Action",
        "SHORTCUTS_KEY": "Shortcut",
        "CLOSE": "Close",
        "SHORTCUT_EDIT_TITLE": "Change Shortcut",
        "SHORTCUT_EDIT_LABEL": "Enter new shortcut for '{}'",
        "SHORTCUT_CONFLICT_TITLE": "Shortcut Conflict",
        "SHORTCUT_CONFLICT_TEXT": "The shortcut '{}' is already assigned to '{}'.",
        "SHORTCUT_OVERRIDE_QUESTION": "Do you want to override it?",
        "SHORTCUT_SEARCH_PLACEHOLDER": "Search shortcuts...",
        "CACHE_CLEANING": "Cleaning cache...",
        "CACHE_CLEANED": "Cache cleaned. Removed {} invalid entries.",
        "CACHE_CLEARED": "Thumbnail cache cleared.",
        "ERROR_DELETING_FILE": "Error trying to delete file:\n{}",
        "RENAME_FILE_TITLE": "Rename File",
        "RENAME_FILE_TEXT": "New name for '{}':",
        "RENAME_EMPTY_NAME": "The file name cannot be empty.",
        "RENAME_ERROR_TITLE": "Rename Error",
        "RENAME_ERROR_EXISTS": "File '{}' already exists.",
        "FILE_RENAMED": "File renamed to {}",
        "CONFIRM_CLEAR_CACHE_TITLE": "Confirm Clear Cache",
        "CONFIRM_CLEAR_CACHE_TEXT": "Are you sure you want to permanently delete the "
        "entire thumbnail cache?",
        "CONFIRM_CLEAR_CACHE_INFO": "This will remove all cached thumbnails from "
        "memory and disk. They will be regenerated as you browse, which may be slow. "
        "This action cannot be undone.",
        "CONFIRM_DELETE_TITLE": "Confirm Permanent Deletion",
        "CONFIRM_DELETE_TEXT": "Do you want to permanently delete this image?",
        "CONFIRM_DELETE_INFO": "File: {}\n\nThis action CANNOT be undone.",
        "SYSTEM_ERROR": "System Error",
        "ERROR_DELETING_FILE": "Error trying to delete file:\n{}",
        "RENAME_FILE_TITLE": "Rename File",
        "RENAME_FILE_TEXT": "New name for '{}':",
        "RENAME_ERROR_TITLE": "Rename Error",
        "RENAME_ERROR_EXISTS": "File '{}' already exists.",
        "FILE_RENAMED": "File renamed to {}",
        "ERROR_RENAME": "Could not rename file: {}",
        "ERROR_JPEG_METADATA_LIMIT": "Metadata size limit exceeded for '{}'. This "
        "JPEG file has too much existing metadata (XMP) to save more.",
        "MAIN_DOCK_TITLE": "",
        "LAYOUTS_TAB": "Layouts",
        "LAYOUTS_TABLE_HEADER": ["Name", "Last Modified"],
        "SAVE_LAYOUT_TITLE": "Save Layout",
        "SAVE_LAYOUT_TEXT": "Enter name for layout:",
        "LAYOUT_NAME_REQUIRED": "A layout name is required.",
        "LAYOUT_EXISTS_TITLE": "Layout already exists",
        "LAYOUT_EXISTS_TEXT": "Do you want to overwrite layout \"{}\"?",
        "LAYOUT_EXISTS_INFO": "This action CANNOT be undone.",
        "LAYOUT_SAVED": "Layout '{0}' saved.",
        "ERROR_SAVING_LAYOUT": "Could not save layout: {}",
        "LOAD_LAYOUT_TITLE": "Load Layout",
        "NO_LAYOUTS_FOUND": "No saved layouts found.",
        "SELECT_LAYOUT": "Select layout:",
        "LAYOUT_SORT_BY": "Sort by:",
        "LAYOUT_SORT_LAST_USED": "Last used",
        "LAYOUT_SORT_NAME": "Name",
        "LAYOUT_SORT_CREATED": "Creation date",
        "LAYOUT_SORT_ORDER": "Order:",
        "LAYOUT_SORT_ASCENDING": "Ascending",
        "LAYOUT_SORT_DESCENDING": "Descending",
        "LAYOUT_SELECTION_HEADERS": ["Name", "Last used", "Created"],
        "ERROR_RECORDING_LAYOUT_USAGE": "Could not update layout usage date: {}",
        "LAYOUT_RESTORED": "Layout restored.",
        "ERROR_LOADING_LAYOUT_TITLE": "{}: Error",
        "ERROR_LOADING_LAYOUT_TEXT": "Failed to load layout file:\n\"{}\"",
        "RENAME_LAYOUT_TITLE": "Rename Layout",
        "RENAME_LAYOUT_TEXT": "New Name:",
        "COPY_LAYOUT_TITLE": "Copy Layout",
        "COPY_LAYOUT_TEXT": "New Name:",
        "LAYOUT_ALREADY_EXISTS": "Layout already exists.",
        "CONFIRM_DELETE_LAYOUT_TITLE": "Confirm Delete",
        "CONFIRM_DELETE_LAYOUT_TEXT": "Delete layout '{}'?",
        "INFO_TAB": "Information",
        "INFO_RATING_LABEL": "Rating:",
        "INFO_COMMENT_LABEL": "Comment:",
        "INFO_VALUES_DIFFER": "Selected files have different values.",
        "COMMENT_APPLY_CHANGES": "Apply Changes",
        "ENTER_COMMENT": "Enter comment...",
        "TAGS_TAB": "Tags",
        "TAG_FILTER_TAB": "Filter",
        "TAG_SEARCH_PLACEHOLDER": "Search tags...",
        "TAG_APPLY_CHANGES": "Apply Changes",
        "TAG_USED_TAGS": "⭐ USED TAGS",
        "TAG_ALL_TAGS": "📂 ALL TAGS",
        "TAG_NEW_TAG_TITLE": "New Tag",
        "SEARCH_BY_TAG": "Search by this tag",
        "SEARCH_BY_TAG_ON_NEW_SESSION": "Search by this tag on a new session",
        "TAG_ADD_TOOLTIP": "Create a new tag",
        "TAG_REFRESH_TOOLTIP": "Refresh available tags from Baloo database",
        "TAG_NEW_TAG_TEXT": "Enter tag name (use / for hierarchy):",
        "SEARCH_ADD_AND": "Add AND this tag to search",
        "SEARCH_ADD_OR": "Add OR this tag to search",
        "FILTER_AND": "AND",
        "FILTER_OR": "OR",
        "FILTER_INVERT": "Invert",
        "FILTER_CLEAR": "Clear",
        "FILTER_TAG_COLUMN": "Tag",
        "FILTER_NOT_COLUMN": "NOT",
        "FILTER_STATS_HIDDEN": "{} items hidden, {} items shown",
        "FILTER_NAME_PLACEHOLDER": "Filter by filename...",
        "FILTER_EXTENSIONS_TITLE": "Show files by extension",
        "FILTER_NO_EXTENSION": "(no extension)",
        "HISTORY_TAB": "History",
        "HISTORY_TABLE_HEADER": ["Name", "Date"],
        "HISTORY_BTN_CLEAR_ALL_TOOLTIP": "Clear All",
        "HISTORY_BTN_DELETE_SELECTED_TOOLTIP": "Delete Selected",
        "HISTORY_BTN_DELETE_OLDER_TOOLTIP": "Delete Older",
        "HISTORY_CLEAR_ALL_TITLE": "Confirm",
        "HISTORY_CLEAR_ALL_TEXT": "Clear entire history?",
        "MAPS_TAB": "Maps",
        "MAP_NO_SELECTION": "No photo selected.",
        "MAP_NO_GPS": "No selected photo has GPS data.",
        "MAP_LOAD_FAILED": "Map library could not be loaded. Check your internet connection.",
        "MAP_OPEN_GOOGLEMAPS": "",
        "MAP_OPEN_GOOGLEMAPS_TOOLTIP": "Open in Google Maps",
        "MAP_SET_LOCATION": "",
        "MAP_SET_LOCATION_TOOLTIP": "Set / edit location",
        "MAP_COPY_LOCATION": "",
        "MAP_COPY_LOCATION_TOOLTIP": "Copy a selected location to other photos",
        "MAP_CLEAR_LOCATION": "",
        "MAP_CLEAR_LOCATION_TOOLTIP": "Clear GPS location",
        "MAP_SELECT_GOOGLE_LOCATION_TITLE": "Choose location",
        "MAP_SELECT_GOOGLE_LOCATION_PROMPT": "Choose the photo location to open in Google Maps:",
        "MAP_COPY_LOCATION_TITLE": "Copy location",
        "MAP_COPY_LOCATION_PROMPT": "Choose the location to copy:",
        "MAP_COPY_LOCATION_ALL": "All selected photos ({})",
        "MAP_COPY_LOCATION_UNGEOLOCATED": "Only photos without a location ({})",
        "MAP_COPY_LOCATION_DONE": "Location copied to {} photo(s).",
        "MAP_LOCATION_ASSIGNED": "Location assigned to {} photo(s).",
        "MAP_COORDINATES_PLACEHOLDER": "Coordinates, Plus Code, or place name",
        "MAP_GO_TO_COORDINATES_TOOLTIP": "Center the map on these coordinates",
        "MAP_INVALID_COORDINATES": "No coordinates or place name found.",
        "MAP_SEARCHING": "Searching for location…",
        "MAP_SEARCH_NOT_FOUND": "No matching location found.",
        "MAP_SEARCH_ERROR": "Location search failed: {}",
        "MAP_SEARCH_COORDINATE": "Searched coordinates — {:.6f}, {:.6f}",
        "MAP_WEBENGINE_MISSING": "Map requires PySide6-WebEngine (QtWebEngineWidgets).",
        "MAP_GPS_WRITE_ERROR": "Could not write GPS data: {}",
        "MAP_GPS_READ_ERROR": "Could not read GPS data.",
        "MAP_CLICK_TO_SET": "Click on the map to set the location.",
        "MAP_EDITING_LOCATION": "Editing location — click to confirm, right-click to cancel.",
        "MAP_UNGEOLOCATED": "Photos without GPS ({}):",
        "PROPERTIES_TITLE": "Properties",
        "PROPERTIES_GENERAL_TAB": "General",
        "PROPERTIES_METADATA_TAB": "Metadata",
        "PROPERTIES_EXIF_TAB": "EXIF",
        "PROPERTIES_FILENAME": "File Name:",
        "PROPERTIES_LOCATION": "Location:",
        "PROPERTIES_SIZE": "Size:",
        "PROPERTIES_CREATED": "Created:",
        "PROPERTIES_MODIFIED": "Modified:",
        "PROPERTIES_ASSIGN_EXIV_DATE": "Assign exiv date",
        "PROPERTIES_DIMENSIONS": "Dimensions:",
        "PROPERTIES_FORMAT": "Format:",
        "PROPERTIES_MEGAPIXELS": "Megapixels:",
        "PROPERTIES_COLOR_DEPTH": "Color Depth:",
        "BITS": "bits",
        "PROPERTIES_TABLE_HEADER": ["Property", "Value"],
        "PROPERTIES_ADD_ATTR": "Add Attribute",
        "PROPERTIES_ADD_ATTR_NAME": "Attribute Name (e.g. user.comment):",
        "PROPERTIES_DELETE_ALL": "Delete All",
        "PROPERTIES_ADD_ATTR_VALUE": "Value for {}:",
        "PROPERTIES_ERROR_SET_ATTR": "Failed to set xattr: {}",
        "PROPERTIES_ERROR_ADD_ATTR": "Failed to add xattr: {}",
        "PROPERTIES_DELETE_ATTR": "Delete Attribute",
        "PROPERTIES_ERROR_DELETE_ATTR": "Failed to remove xattr: {}",
        "EXIV2_NOT_INSTALLED": "exiv2 library not installed. Install python exiv2.",
        "NO_METADATA_FOUND": "No metadata found (EXIF/XMP/IPTC).",
        "VIEWER_MENU_SLIDESHOW": "Slideshow",
        "VIEWER_MENU_STOP_SLIDESHOW": "Stop Slideshow",
        "VIEWER_MENU_START_SLIDESHOW": "Start Slideshow",
        "VIEWER_MENU_START_REVERSE_SLIDESHOW": "Start Reverse Slideshow",
        "VIEWER_MENU_STOP_REVERSE_SLIDESHOW": "Stop Reverse Slideshow",
        "VIEWER_MENU_SET_INTERVAL": "Set Interval...",
        "VIEWER_MENU_ROTATE": "Rotate",
        "VIEWER_MENU_ROTATE_LEFT": "Left",
        "VIEWER_MENU_ROTATE_RIGHT": "Right",
        "VIEWER_MENU_EXIT_FULLSCREEN": "Exit Fullscreen ",
        "VIEWER_MENU_ENTER_FULLSCREEN": "Fullscreen",
        "VIEWER_MENU_RENAME": "Rename",
        "VIEWER_MENU_FIT_SCREEN": "Fit to Screen / Actual Size",
        "VIEWER_MENU_SHOW_FILMSTRIP": "Show Filmstrip",
        "VIEWER_MENU_FLIP": "Flip",
        "VIEWER_MENU_FLIP_H": "Horizontal",
        "VIEWER_MENU_PAUSE_ANIMATION": "Pause Animation",
        "VIEWER_MENU_RESUME_ANIMATION": "Resume Animation",
        "VIEWER_MENU_FLIP_V": "Vertical",
        "VIEWER_MENU_SHOW_STATUSBAR": "Show Status Bar",
        "VIEWER_MENU_TAGS": "Quick tags",
        "VIEWER_MENU_RATING": "Rating",
        "DELETE_RATING": "Delete rating",
        "VIEWER_MENU_CROP": "Crop Mode",
        "VIEWER_MENU_SAVE_CROP": "Save Selection...",
        "VIEWER_MENU_COPY_PATH": "Copy File Path",
        "VIEWER_MENU_COPY_IMAGE": "Copy Image to Clipboard",
        "VIEWER_MENU_DETECT_AREAS": "Regions management",
        "VIEWER_MENU_DETECT_FACES": "Detect faces",
        "VIEWER_MENU_DETECT_PETS": "Detect pets",
        "VIEWER_MENU_ADD_FACE": "Add face",
        "VIEWER_MENU_ADD_PET": "Add pet",
        "VIEWER_MENU_ADD_BODY": "Add body",
        "VIEWER_MENU_ADD_OBJECT": "Add object",
        "VIEWER_MENU_ADD_LANDMARK": "Add landmark",
        "VIEWER_MENU_MANIPULATE": "Manipulate view",
        "VIEWER_MENU_ZOOM": "Zoom",
        "VIEWER_MENU_ZOOM_IN": "Zoom In",
        "VIEWER_MENU_ZOOM_OUT": "Zoom Out",
        "SAVE_CROP_TITLE": "Save Cropped Image",
        "VIEWER_MENU_COMPARE": "Comparison Mode",
        "VIEWER_MENU_COMPARE_1": "Single View",
        "VIEWER_MENU_COMPARE_2": "2 Images",
        "VIEWER_MENU_COMPARE_4": "4 Images",
        "VIEWER_MENU_LINK_PANES": "Link Panes",
        "SAVE_CROP_FILTER": "Images (*.jpg *.jpeg *.png *.bmp *.webp)",
        "SLIDESHOW_INTERVAL_TITLE": "Slideshow Interval",
        "SLIDESHOW_INTERVAL_TEXT": "Seconds:",
        "CONTEXT_MENU_VIEW": "View",
        "CONTEXT_MENU_OPEN": "Open",
        "CONTEXT_MENU_OPEN_SEARCH_LOCATION": "Open and search location",
        "CONTEXT_MENU_OPEN_DEFAULT_APP": "Open location with Dolphin",
        "CONTEXT_MENU_OPEN_WITH_DOLPHIN": "Open with Dolphin",
        "REVERSE_IMAGE_SEARCH": "Reverse Image Search",
        "REVERSE_IMAGE_SEARCH_ALL": "All available",
        "REVERSE_IMAGE_SEARCH_BING": "Bing",
        "REVERSE_IMAGE_SEARCH_GOOGLE": "Google",
        "REVERSE_IMAGE_SEARCH_TINEYE": "TinEye",
        "REVERSE_IMAGE_SEARCH_YANDEX": "Yandex",
        "WIKIPEDIA_SEARCHING": "Searching…",
        "MAP_READING_GPS": "Reading GPS data…",
        "DONT_ASK_AGAIN": "Don't ask again",
        "REVERSE_IMAGE_SEARCH_CONFIRM": "The image will be uploaded to a public temporary host (uguu.se) so the search engines can read it. Continue?",
        "CONTEXT_MENU_OPEN_BAGHEERAVIEW": "Open location with BagheeraView",
        "CONTEXT_MENU_FULLSCREEN_VIEWER": "Open in Fullscreen Viewer",
        "CONTEXT_MENU_MOVE_TO": "Move to...",
        "CONTEXT_MENU_COPY_TO": "Copy to...",
        "CONTEXT_MENU_MODIFY": "Modify Image",
        "CONTEXT_MENU_ROTATE": "Rotate",
        "CONTEXT_MENU_ROTATE_LEFT": "Left",
        "CONTEXT_MENU_ROTATE_RIGHT": "Right",
        "CONTEXT_MENU_FLIP": "Flip",
        "CONTEXT_MENU_FLIP_HORIZONTALLY": "Horizontal",
        "CONTEXT_MENU_FLIP_VERTICALLY": "Vertical",
        "CONTEXT_MENU_TRASH": "Move to Trash",
        "CONTEXT_MENU_CLIPBOARD": "Clipboard",
        "CONTEXT_MENU_COPY_FILE": "Copy File URL",
        "CONTEXT_MENU_COPY_DIR": "Copy Directory Path",
        "CONTEXT_MENU_PROPERTIES": "Properties",
        "CONTEXT_MENU_NO_APPS_FOUND": "No apps found",
        "CONTEXT_MENU_REGENERATE": "Regenerate Thumbnail",
        "CONTEXT_MENU_ERROR_LISTING_APPS": "Error listing apps",
        "CONTEXT_MENU_RENAME": "Rename...",
        "CONTEXT_MENU_DELETE": "Delete",
        "CONTEXT_MENU_SELECT_ALL": "Select All",
        "CONTEXT_MENU_SELECT_NONE": "Select None",
        "CONTEXT_MENU_INVERT_SELECTION": "Invert Selection",
        "CONFIRM_OVERWRITE_TITLE": "Confirm Overwrite",
        "CONFIRM_OVERWRITE_TEXT": "File already exists in destination:\n{}\n\nDo "
        "you want to overwrite it?",
        "ERROR_MOVE_FILE": "Could not move file: {}",
        "ERROR_COPY_FILE": "Could not copy file: {}",
        "MOVED_TO": "Moved to {}",
        "FS_WATCHER_TOOLTIP": "File System Watcher (monitoring active directories)",
        "COPIED_TO": "Copied to {}",
        "ERROR_ROTATE_IMAGE": "Could not rotate image: {}",
        "UNSAFE_IMAGE_MODIFICATION": "This image cannot be safely rotated or flipped. "
        "The file has not been modified:\n{}",
        "ERROR_MODIFY_IMAGE": "Could not safely modify the image. "
        "The original file has not been modified:\n{}",
        "PREPARING_QUERY": "Preparing query...",
    },
    "es": {
        "READY": "Listo",
        "SEARCH": "Buscar",
        "SELECT": "Seleccionar",
        "ERROR": "Error",
        "FILE_NOT_FOUND": "Archivo no encontrado",
        "WARNING": "Advertencia",
        "INFO": "Información",
        "LOAD": "Cargar",
        "SAVE": "Guardar",
        "CREATE": "Crear",
        "CANCEL": "Cancelar",
        "ACCEPT": "Aceptar",
        "OVERWRITE": "Sobrescribir",
        "WIKIPEDIA_EXISTING_TEXT": "El editor ya contiene texto. ¿Qué deseas "
        "hacer con el contenido de Wikipedia?",
        "WIKIPEDIA_APPEND": "Añadir",
        "WIKIPEDIA_TITLE": "Selector de artículos de Wikipedia",
        "WIKIPEDIA_SEARCH_PLACEHOLDER": "Introduce la búsqueda...",
        "WIKIPEDIA_LANGUAGES_PLACEHOLDER": "Idiomas (p. ej., en,es,gl,ja,ko,zh)",
        "WIKIPEDIA_SEARCH": "Buscar",
        "WIKIPEDIA_LANGUAGE_COLUMN": "Idioma",
        "WIKIPEDIA_ARTICLE_COLUMN": "Título",
        "WIKIPEDIA_ACCEPT": "Aceptar",
        "WIKIPEDIA_ERROR_LOADING": "Error al cargar el resumen del artículo: {}",
        "WIKIPEDIA_TAG_TOOLTIP": "Buscar en Wikipedia la etiqueta actual",
        "TAG_INFO_TITLE": "Información de la etiqueta - {}",
        "TAG_INFO_NEW": "Nuevo",
        "TAG_INFO_SAVE": "Guardar",
        "TAG_INFO_SAVE_AS_TEMPLATE": "Guardar como plantilla",
        "TAG_INFO_DELETE": "Borrar",
        "TAG_INFO_DELETE_TAG": "Borrar información del tag",
        "TAG_INFO_DELETE_TEMPLATE": "Borrar plantilla",
        "TAG_INFO_FIND": "Buscar",
        "TAG_INFO_EDIT": "Editar",
        "TAG_INFO_WEB_SEARCH": "Buscar en la web",
        "TAG_INFO_TEMPLATE_NAME": "Nombre de la plantilla:",
        "TAG_INFO_SELECT_TEMPLATE": "Selecciona una plantilla",
        "TAG_INFO_SELECT_TAG": "Selecciona un tag con información",
        "TAG_INFO_FILTER": "Filtrar tags...",
        "TAG_INFO_CONFIRM_DELETE_TAG": "¿Borrar la información asociada a '{}'?",
        "TAG_INFO_CONFIRM_DELETE_TEMPLATE": "¿Borrar la plantilla '{}'?",
        "TAG_INFO_CONFIRM_REASSOCIATE": "¿Sustituir la información asociada actualmente a '{}'?",
        "TAG_INFO_CONFIRM_OVERWRITE_TEMPLATE": "¿Sobrescribir la plantilla existente '{}'?",
        "TAG_INFO_UNSAVED_CHANGES": "Hay cambios sin guardar. ¿Guardarlos antes de cambiar la asociación?",
        "TAG_INFO_CONFIRM_CLOSE": "La información del tag tiene cambios sin guardar. ¿Guardarlos antes de cerrar?",
        "TAG_INFO_DISCARD": "Descartar",
        "TAG_INFO_SELECT": "Seleccionar",
        "TAG_INFO_YES": "Sí",
        "TAG_INFO_NO": "No",
        "TAG_INFO_TEMPLATE_NAME_REQUIRED": "Introduce un nombre para la plantilla.",
        "TAG_INFO_BROWSER_ERROR": "No se pudo abrir el navegador web.",
        "TAG_INFO_NO_TEMPLATES": "No hay plantillas disponibles",
        "TAG_INFO_NO_MATCHES": "No hay tags coincidentes",
        "ADD_TAG_TO_QUICK_TAGS": "Añadir etiqueta a accesos rápidos",
        "REMOVE_TAG_FROM_QUICK_TAGS": "Eliminar etiqueta de accesos rápidos",
        "QUICK_TAG_ADDED": "Etiqueta '{}' añadida a los accesos rápidos.",
        "QUICK_TAG_REMOVED": "Etiqueta '{}' eliminada de los accesos rápidos.",
        "QUICK_TAG_NOT_FOUND": "La etiqueta '{}' no estaba en los accesos rápidos.",
        "QUICK_TAGS": "Etiquetas rápidas",
        "QUICK_TAG_ADD_TAG": "Añadir etiqueta",
        "RENAME_TAGS_ALL": "Renombrar etiqueta en todos los archivos",
        "RENAME_TAGS_VIEWED": "Renombrar etiqueta sólo en archivos visibles",
        "RENAME_TAG_TITLE": "Renombrar Etiqueta",
        "RENAME_TAG_LABEL": "Ruta del tag:",
        "RENAME_TAG_ITEMS_COUNT": "Nº de elementos con este tag: {}",
        "BATCH_REGIONS_TITLE": "Regiones",
        "BATCH_REGIONS_SCAN_TITLE": "Buscar personas y mascotas",
        "BATCH_REGION_LABEL": "Región:",
        "BATCH_FACES": "Caras",
        "BATCH_PETS": "Mascotas",
        "BATCH_DISPLAYED_ONLY": "Buscar solo en las imágenes mostradas",
        "BATCH_ITEMS_COUNT": "Número de imágenes en las que buscar: {}",
        "BATCH_FORCE_TAG": "Etiqueta forzada:",
        "BATCH_PET_TAG_REQUIRED": "Es obligatorio indicar una etiqueta para las mascotas.",
        "BATCH_NO_ENGINE": "No hay un motor o modelo de detección disponible para este tipo de región.",
        "BATCH_WRITE_ERROR": "No se pudieron guardar las regiones de {}.",
        "BATCH_EXIV2_REQUIRED": "Se necesita la biblioteca exiv2 para guardar regiones.",
        "BATCH_NO_IMAGES": "No hay imágenes en las que buscar.",
        "RENAME_TAG_PERSON_CONFIRM_TEXT": "Este renombrado parcial actualizará "
        "{} registro(s) de reconocimiento de personas de '{}' a '{}'. También "
        "afectará a registros fuera de los archivos seleccionados y puede "
        "afectar al reconocimiento de personas. ¿Continuar?",
        "EDIT_TAG_INFO": "Editar la información de la etiqueta",
        "COPY": "Copiar",
        "DELETE": "Eliminar",
        "UNKNOWN": "Desconocido",
        "MENU_LANGUAGE": "Idioma",
        "RESTART_REQUIRED_TITLE": "Reinicio Requerido",
        "RESTART_REQUIRED_TEXT": "El idioma se ha cambiado a {language}.\nPor favor, "
        "reinicie la aplicación para que los cambios surtan efecto.",
        "SORT_NAME_ASC": "Nombre ↑",
        "SORT_NAME_DESC": "Nombre ↓",
        "SORT_DATE_ASC": "Fecha ↑",
        "SORT_DATE_DESC": "Fecha ↓",
        "VIEW_MODE_FLAT": "Plano",
        "MENU_VIEW_MODE": "Modo de Vista",
        "FILTERED_COUNT": "Filtrados: {}",
        "VIEW_MODE_DAY": "Separar por Día",
        "VIEW_MODE_WEEK": "Separar por Semana",
        "MENU_FIND_SIMILAR": "Buscar imágenes similares",
        "SIMILAR_SEARCH_TITLE": "Imágenes similares a '{}'",
        "SIMILAR_SEARCH_INVALID_SELECTION": "El área seleccionada no contiene imagen.",
        "SIMILAR_SEARCH_ERROR": "Error al buscar imágenes similares: {}",
        "SIMILAR_SEARCH_PROGRESS": "Buscando imágenes similares: {} encontradas...",
        "RESCAN": "Buscar de nuevo",
        "SIMILAR_SEARCH_VISIBLE_ONLY": "Buscar solo en las imágenes mostradas",
        "SIMILAR_SEARCH_VISIBLE_ONLY_TOOLTIP": "Si está marcado, la búsqueda se "
        "limita a las imágenes mostradas actualmente en la cuadrícula de miniaturas.",
        "VIEW_MODE_MONTH": "Separar por Mes",
        "VIEW_MODE_YEAR": "Separar por Año",
        "VIEW_MODE_RATING": "Separar por Valoración",
        "FILTERED_ZERO": "Filtrados: 0",
        "VIEW_MODE_FOLDER": "Separar por Carpeta",
        "LOAD_MORE_TOOLTIP": f"Cargar {APP_CONFIG.get('scan_batch_size', 64)} imágenes "
        "más (Ctrl+D)",
        "LOAD_ALL_TOOLTIP": "Cargar todas las imágenes (Ctrl+Shift+D)",
        "LOAD_ALL_TOOLTIP_ALT": "Cancelar cargar todas las images (Ctrl+Shift+D)",
        "CONFIRM_LOAD_ALL_TITLE": "Confirmar carga",
        "CONFIRM_LOAD_ALL_TEXT": "¿Seguro que quieres cargar las {} imágenes "
        "restantes?",
        "DONE_SCAN": "Hecho: {} imágenes",
        "LOADING_SCAN": "Cargando... {} / {}",
        "GROUP_HEADER_FORMAT": "{group_name} - {count} fotos",
        "GROUP_HEADER_FORMAT_SINGULAR": "{group_name} - 1 foto",
        "GROUP_BY_WEEK_FORMAT": "{year} - Semana {week}",
        "MONTH_NAMES": (
            "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
            "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre",
            "Diciembre",
        ),
        "GROUP_BY_RATING_FORMAT": "{stars} Estrellas",
        "VIEW_MODE_TAGS_PERSON": "Separar por Persona",
        "VIEW_MODE_TAGS_PET": "Separar por Mascota",
        "VIEW_MODE_TAGS_BODY": "Separar por Cuerpo",
        "VIEW_MODE_TAGS_OBJECT": "Separar por Objeto",
        "VIEW_MODE_TAGS_LANDMARK": "Separar por Lugar",
        "GROUP_BY_TAG_UNCLASSIFIED": "Sin clasificar",
        "SETTINGS_REGION_TAGS_DUPLICATE_TITLE": "Etiqueta raíz duplicada",
        "SETTINGS_REGION_TAGS_DUPLICATE_TEXT": "La etiqueta raíz '{tag}' está en {first} y en {second}. "
        "Una etiqueta raíz solo puede pertenecer a un tipo de región.",
        "SHUTTING_DOWN": "Cerrando...",
        "LOADED_PARTIAL": "Cargadas {} / {}",
        "HIGH_RES_GENERATED": "Miniaturas de alta resolución generadas.",
        "SCANNING_DIRS": "Escaneando directorios...",
        "SELECT_IMAGE_TITLE": "Seleccionar Imagen",
        "VIEWER_TITLE_PAUSED": " [Pausado]",
        "IMAGE_NOT_IN_VIEW": "La imagen '{}' no está en la vista actual.",
        "VIEWER_TITLE_SLIDESHOW": " [Presentación]",
        "RENAME_VIEWER_TITLE": "Renombrar Archivo",
        "RENAME_VIEWER_TEXT": "Nuevo nombre para '{}':",
        "RENAME_VIEWER_ERROR_EXISTS": "El archivo '{}' ya existe.",
        "RENAME_VIEWER_ERROR_SYSTEM": "Error de Sistema",
        "RENAME_VIEWER_ERROR_TEXT": "No se pudo renombrar el archivo: {}",
        "ADD_FACE_TITLE": "Añadir Rostro",
        "ADD_PET_TITLE": "Añadir Mascota",
        "ADD_BODY_TITLE": "Añadir Cuerpo",
        "ADD_OBJECT_TITLE": "Añadir Objeto",
        "ADD_LANDMARK_TITLE": "Añadir Lugar",
        "ADD_FACE_LABEL": "Nombre:",
        "ADD_PET_LABEL": "Nombre:",
        "ADD_BODY_LABEL": "Nombre:",
        "ADD_OBJECT_LABEL": "Nombre:",
        "ADD_LANDMARK_LABEL": "Nombre:",
        "NEXT_AREA": "Próxima región: {}",
        "DELETE_AREA_TITLE": "Eliminar región",
        "REMOVE_PERSON_RECOGNITION_DATA":
        "Eliminar datos de reconocimiento de personas",
        "PERSON_RECOGNITION_TITLE": "Reconocimiento de personas",
        "PERSON_RECOGNITION_DATA_REMOVED":
        "Se eliminaron los datos de reconocimiento de personas.",
        "PERSON_RECOGNITION_DATA_NOT_FOUND":
        "No se encontraron datos de reconocimiento de personas para esta región.",
        "CREATE_TAG_TITLE": "Crear Etiqueta",
        "CREATE_TAG_TEXT": "La etiqueta para '{}' no existe. ¿Deseas crear una nueva?",
        "NEW_PERSON_TAG_TITLE": "Nueva Etiqueta de Persona",
        "NEW_PERSON_TAG_TEXT": "Introduce la ruta completa de la etiqueta:",
        "NEW_PET_TAG_TITLE": "Nueva Etiqueta de Mascota",
        "NEW_PET_TAG_TEXT": "Introduce la ruta completa de la etiqueta:",
        "NEW_BODY_TAG_TITLE": "Nueva Etiqueta de Cuerpo",
        "NEW_BODY_TAG_TEXT": "Introduce la ruta completa de la etiqueta:",
        "NEW_OBJECT_TAG_TITLE": "Nueva Etiqueta de Objeto",
        "NEW_OBJECT_TAG_TEXT": "Introduce la ruta completa de la etiqueta:",
        "NEW_LANDMARK_TAG_TITLE": "Nueva Etiqueta de Lugar",
        "NEW_LANDMARK_TAG_TEXT": "Introduce la ruta completa de la etiqueta:",
        "SELECT_TAG_TITLE": "Seleccionar Etiqueta",
        "SELECT_TAG_TEXT": "Se encontraron múltiples etiquetas para '{}'. Por favor, "
        "selecciona la correcta:",
        "FACE_NAME_TOOLTIP": "Escribe un nombre o selecciónalo del historial.",
        "CLEAR_TEXT_TOOLTIP": "Limpiar el campo de texto",
        "RENAME_REGION": "Renombrar",
        "RENAME_REGION_TITLE": "Renombrar región",
        "RENAME_REGION_TOOLTIP": "Renombrar la región seleccionada",
        "RENAME_LAYOUT": "Renombrar diseño",
        "RENAME_LAYOUT_TOOLTIP": "Renombrar el diseño seleccionado",
        "SHOW_FACES": "Mostrar Rostros y otras regiones",
        "DETECT_FACES": "Detectar Rostros",
        "DETECT_PETS": "Detectar Mascotas",
        "DETECT_BODIES": "Detectar Cuerpos",
        "NO_FACE_LIBS": "No se encontraron librerías de detección de rostros. Instale "
        "'mediapipe' o 'face_recognition'.",
        "THUMBNAIL_NO_NAME": "Sin nombre",
        "THUMBNAIL_NO_TAGS": "Sin etiquetas",
        "MENU_ABOUT": "Acerca de",
        "MENU_ABOUT_TITLE": "Acerca de {}",
        "MENU_ABOUT_TEXT": "<b>{0}</b> v{1}<br><br>Un visor y gestor de imágenes no "
        "demasiado simple para KDE con soporte para Baloo.<br><br>Hecho con vibe coding por "
        "{2} (la IA se encargó de teclear), pero sobre todo gracias al trabajo de la "
        "buena gente de KDE y Qt.",
        "MENU_CACHE": "Caché",
        "MENU_CACHE_MAINTENANCE": "Mantenimiento de caché",
        "MENU_CLEAR_CACHE": "Limpiar caché ({} ítems, {:.1f} MB, {:.1f} MB en disco)",
        "MENU_CLEAN_CACHE": "Limpiar entradas de caché inválidas",
        "MENU_CLEAN_METADATA_CACHE": "Limpiar caché de metadatos obsoletos",
        "MENU_CLEAN_DIRECTORY_CACHE": "Limpiar caché de directorios obsoletos",
        "MENU_SHOW_TAGS": "Mostrar Etiquetas",
        "MENU_SHOW_INFO": "Mostrar Información",
        "MENU_SHOW_BOOKMARKS": "Mostrar marcadores",
        "METADATA_TAB": "Metadatos",
        "BROWSE_TAB": "Explorar",
        "BOOKMARKS_TAB": "Marcadores",
        "BOOKMARKS_SEARCH_PLACEHOLDER": "Buscar marcadores...",
        "BOOKMARKS_TABLE_HEADER": ["Comentario", "Consulta", "Atajo", "Grupo", "Orden"],
        "ADD_BOOKMARK_TOOLTIP": "Añadir búsqueda actual a marcadores",
        "ADD_BOOKMARK": "Añadir Marcador",
        "OVERWRITE_BOOKMARK": "Sobrescribir Marcador",
        "LOAD_BOOKMARK": "Cargar Marcador",
        "LOAD_BOOKMARK_TOOLTIP": "Cargar marcador",
        "EDIT_BOOKMARK": "Editar Marcador",
        "BOOKMARK_SHORTCUTS_KEY": "Atajo de Marcador",
        "BOOKMARK_SHORTCUTS_KEY_TOOLTIP": "Asignar un atallo ao marcador",
        "DELETE_BOOKMARK": "Borrar Marcador",
        "DELETE_BOOKMARK_TOOLTIP": "Borrar marcador",
        "MOVE_BOOKMARK_UP": "Mover Marcador Arriba",
        "MOVE_BOOKMARK_DOWN": "Mover Marcador Abaixo",
        "MOVE_BOOKMARK_UP_TOOLTIP": "Mover marcador arriba",
        "MOVE_BOOKMARK_DOWN_TOOLTIP": "Mover marcador abaixo",
        "OVERWRITE_BOOKMARK_TOOLTIP": "Sobrescribir marcador con la búsqueda actual",
        "EDIT_BOOKMARK_TOOLTIP": "Editar comentario, consulta, grupo y orden del marcador",
        "EDIT_BOOKMARK_TITLE": "Editar marcador",
        "BOOKMARK_COMMENT_LABEL": "Comentario:",
        "BOOKMARK_QUERY_LABEL": "Consulta:",
        "BOOKMARK_GROUP_LABEL": "Grupo:",
        "BOOKMARK_SORT_LABEL": "Orden:",
        "BOOKMARK_UNCHANGED": "(Mantener actual)",
        "EDIT_COMMENT_TITLE": "Editar Comentario",
        "EDIT_COMMENT_TEXT": "Comentario para '{}':",
        "EDIT_SHORTCUT_TITLE": "Asignar Atajo",
        "EDIT_SHORTCUT_TEXT": "Pulsa las teclas para '{}':",
        "MOVE_UP": "Subir",
        "MOVE_DOWN": "Bajar",
        "MENU_SHOW_FILTER": "Mostrar Filtro",
        "MENU_SHOW_LAYOUTS": "Mostrar Diseños",
        "MENU_SHOW_HISTORY": "Mostrar Historial",
        "MENU_SHOW_MAPS": "Mostrar mapas",
        "MENU_SETTINGS": "Opciones",
        "SETTINGS_GROUP_DUPLICATES": "Duplicados",
        "MENU_DUPLICATES": "Duplicados",
        "MENU_DETECT_CURRENT_SEARCH": "Detectar en búsqueda actual",
        "MENU_DETECT_ALL": "Detectar en todos los archivos",
        "MENU_FORCE_FULL_ALL_ANALYSIS": "Detectar en todos los archivos ignorando la caché",
        "MENU_FORCE_FULL_ANALYSIS": "Detectar en búsqueda actual ignorando la caché",
        "MENU_REVIEW_IGNORED": "Revisar parejas ignoradas",
        "MENU_HASHES_MAINTENANCE": "Mantenimiento de hashes",
        "MENU_CLEAN_UP_HASHES": "Limpiar",
        "MENU_REPAIR_DATABASE": "Reparar índice",
        "MENU_CLEAR_EXCEPTIONS": "Borrar parejas ignoradas",
        "CONFIRM_CLEAR_EXCEPTIONS_TITLE": "Confirmar borrado de parejas ignoradas",
        "CONFIRM_CLEAR_EXCEPTIONS_TEXT": "¿Seguro que quieres borrar todas las parejas "
        "de duplicados ignoradas? Se volverán a detectar en el próximo escaneo.",
        "REPAIRING_DATABASE": "Reparando índice de duplicados...",
        "MENU_CLEAR_HASHES": "Limpiar hashes ({} ítems, {:.1f} MB en disco)",
        "CONFIRM_CLEAR_HASHES_TITLE": "Confirmar Limpieza de Hashes",
        "CONFIRM_CLEAR_HASHES_TEXT": "¿Seguro que quieres eliminar permanentemente "
        "toda la base de datos de hashes?",
        "CONFIRM_CLEAR_HASHES_INFO": "Esto eliminará todos los hashes de imágenes "
        "calculados. Se recalcularán a medida que detectes duplicados, lo que puede "
        "ser lento. Esta acción no se puede deshacer.",
        "SETTINGS_DUPLICATE_METHOD_LABEL": "Método:",
        "SETTINGS_DUPLICATE_METHOD_TOOLTIP": "Selecciona el método para la detección "
        "de duplicados.",
        "METHOD_HISTOGRAM_HASHING": "Histograma + Hashing",
        "METHOD_RESNET": "ResNet (Basado en IA)",
        "SETTINGS_DUPLICATE_TRANSITIVE_IGNORE_LABEL": "Deducir parejas ignoradas",
        "SETTINGS_DUPLICATE_TRANSITIVE_IGNORE_TOOLTIP": "Si se mantienen A-B y B-C, ignora "
        "también A-C salvo que sea más parecida que ellas o un duplicado exacto.",
        "SETTINGS_DUPLICATE_CONFIRM_DELETE_LABEL": "Confirmar antes de borrar "
        "duplicados",
        "SETTINGS_DUPLICATE_WHITELIST_LABEL": "Lista blanca (carpetas a incluir):",
        "SETTINGS_DUPLICATE_WHITELIST_TOOLTIP": "Rutas de carpetas separadas por comas "
        "para escanear al usar 'Detectar todos'.",
        "SETTINGS_DUPLICATE_BLACKLIST_LABEL": "Lista negra (carpetas a excluir):",
        "SETTINGS_DUPLICATE_BLACKLIST_TOOLTIP": "Rutas de carpetas separadas por comas "
        "para ignorar durante escaneos de 'Detectar todos'.",
        "SETTINGS_DUPLICATE_SCAN_COUNT_LABEL": "Imágenes encontradas para 'Detectar "
        "todos': {}",
        "SETTINGS_DEFAULT_DELETE_TO_TRASH_LABEL": "La tecla Supr envía a la papelera "
        "por defecto",
        "SETTINGS_DEFAULT_DELETE_TO_TRASH_TOOLTIP": "Si está marcada, al pulsar la "
        "tecla Supr se moverán los archivos a la papelera. Si no, se eliminarán "
        "permanentemente.",
        "SETTINGS_DUPLICATE_CONFIRM_DELETE_TOOLTIP": "Muestra un diálogo de "
        "confirmación antes de mover una imagen duplicada a la papelera.",
        "SETTINGS_DUPLICATE_THRESHOLD_LABEL": "Umbral de similitud de imágenes duplicadas:",
        "SETTINGS_DUPLICATE_THRESHOLD_TOOLTIP": "Establece el umbral de similitud "
        "(50-100%). Valores más altos significan que las imágenes deben ser más "
        "parecidas para considerarse duplicadas.",
        "CONFIRM_DUPLICATE_THRESHOLD_TITLE": "Confirmar cambio de umbral de similitud",
        "CONFIRM_DUPLICATE_THRESHOLD_TEXT": "Al cambiar el valor del umbral de similitud de "
        "duplicados se borrarán las cachés de búsqueda existentes al grabar la configuración.\n\n¿Desea continuar?",
        "SETTINGS_SIMILAR_THRESHOLD_LABEL": "Umbral de similitud de imágenes similares:",
        "SETTINGS_SIMILAR_THRESHOLD_TOOLTIP": "Establece el umbral de similitud "
        "para imágenes similares (40-100%). Valores más altos significan que las "
        "imágenes deben ser más parecidas para considerarse similares.",
        "SETTINGS_DUPLICATE_AI_ENABLED_LABEL": "Usar similitud por IA (FAISS/MediaPipe) "
        "para la detección de duplicados",
        "SETTINGS_DUPLICATE_AI_THRESHOLD_LABEL": "Umbral de similitud IA:",
        "SETTINGS_DUPLICATE_AI_THRESHOLD_TOOLTIP": "Establece el umbral de similitud IA "
        "(70-100%) usado por la detección de duplicados. Valores más altos reportan "
        "menos imágenes similares y más seguras. Es independiente del umbral de hash.",
        "SETTINGS_DUPLICATE_AI_MISSING_LIBS": "Las librerías 'faiss' y 'mediapipe' son "
        "necesarias para la detección de similitud por IA pero no se encontraron. "
        "Esta función está deshabilitada.",
        "SETTINGS_DUPLICATE_MISSING_LIBS": "La librería 'imagehash' es necesaria "
        "para la detección de duplicados pero no se ha encontrado. Esta función "
        "está desactivada.",
        "MENU_DETECT_DUPLICATES": "Detectar Duplicados",
        "DUPLICATE_WHITELIST_EMPTY": "La lista blanca está vacía. Por favor, "
        "configúrela en Opciones.",
        "DUPLICATE_DETECTION_TITLE": "Detección de Duplicados",
        "DUPLICATE_ALREADY_RUNNING": "La detección de duplicados ya está en curso.",
        "DUPLICATE_NO_IMAGES": "No hay imágenes cargadas para detectar duplicados.",
        "DUPLICATE_STARTING": "Iniciando detección de duplicados...",
        "DUPLICATE_PROGRESS": "Detección de duplicados: {message} ({current}/{total})",
        "DUPLICATE_NONE_FOUND": "No se encontraron duplicados.",
        "DUPLICATE_FOUND_TITLE": "Duplicados Encontrados",
        "DUPLICATE_FOUND_MSG": "Se encontraron los siguientes duplicados:\n",
        "DUPLICATE_FOUND_MORE": "... y {count} más.",
        "DUPLICATE_FINISHED": "Detección de duplicados finalizada.",
        "DUPLICATE_MSG_HASHING": "Procesando {filename}",
        "DUPLICATE_MSG_CHECKING": "Comprobando {filename}",
        "DUPLICATE_MSG_ANALYZING": "Analizando {filename}",
        "DUPLICATE_MSG_LOADING_PENDING": "Cargando duplicados pendientes: {filename}",
        "DUPLICATE_CACHE_ERROR": "Error en la caché de duplicados: {error}",
        "DUPLICATE_IGNORE_ERROR": "No se pudo guardar la pareja ignorada. Comprueba que ambos archivos sean accesibles.",
        "DUPLICATE_MANAGER_TITLE": "Gestionar Imágenes Duplicadas",
        "DUPLICATE_DELETE_LEFT": "Papelera Izquierda",
        "DUPLICATE_DELETE_RIGHT": "Papelera Derecha",
        "CONFIRM_TRASH_TITLE": "Mover a la papelera",
        "CONFIRM_TRASH_TEXT": "¿Deseas mover esta imagen a la papelera?",
        "DUPLICATE_KEEP_BOTH": "Mantener Ambas (Ignorar)",
        "DUPLICATE_KEEP_BOTH_TOOLTIP": "Mantener Ambas (Ignorar). Ctrl+clic: ignora todas "
        "las parejas de la lista. Mayús+clic: deshace el último ignorar",
        "DUPLICATE_KEEP_GROUP": "Mantener Grupo",
        "DUPLICATE_KEEP_GROUP_TOOLTIP": "Mantiene todas las imágenes del grupo actual (ignora "
        "todas sus parejas). Mayús+clic en Mantener Ambas lo deshace",
        "DUPLICATE_COL_GROUP": "Grupo",
        "DUPLICATE_GROUP_TOOLTIP": "Grupo {group}: {files} imágenes, {pairs} parejas",
        "DUPLICATE_INFERRED_IGNORES": "{count} parejas más ignoradas por deducción",
        "DUPLICATE_UNDO_IGNORE_NOTHING": "No hay ninguna acción de ignorar que deshacer.",
        "DUPLICATE_UNDO_IGNORE_MISSING": "Algunas parejas no se pudieron restaurar porque "
        "uno de sus ficheros ya no existe.",
        "DUPLICATE_SKIP": "Omitir",
        "DUPLICATE_REMOVE_IGNORED": "Eliminar de ignorados",
        "DUPLICATE_INFO_FORMAT": "{size} - {width}x{height}",
        "DUPLICATE_TAB_SIDE_BY_SIDE": "Lado a lado",
        "DUPLICATE_TAB_OVERLAY": "Superposición",
        "DUPLICATE_OVERLAY_TOGGLE": "Alternar",
        "DUPLICATE_OVERLAY_SPLIT": "Cortinilla",
        "DUPLICATE_OVERLAY_DIFFERENCE": "Diferencia",
        "DUPLICATE_OVERLAY_OPACITY": "Opacidad",
        "DUPLICATE_OVERLAY_OPACITY_LABEL": "Opacidad de la capa superior: {value}%",
        "DUPLICATE_OVERLAY_RESET": "Restablecer vista / alineación",
        "DUPLICATE_OVERLAY_RESET_TOOLTIP": "Restablece el zoom y la posición de la capa superior",
        "DUPLICATE_OVERLAY_RESET_SPLIT_TOOLTIP": "Restablece zoom/posición y centra el divisor",
        "DUPLICATE_OVERLAY_RESET_OPACITY_TOOLTIP": "Restablece zoom/posición y pone la opacidad al 50 %",
        "DUPLICATE_OVERLAY_SWAP": "Intercambiar capas",
        "DUPLICATE_OVERLAY_SWAP_TOOLTIP": "Intercambia qué imagen actúa como capa superior e inferior",
        "DUPLICATE_OVERLAY_MOUSE_HINT": "Rueda/arrastrar: ambas capas · Shift: solo la superior · "
        "Ctrl: solo la inferior · Doble clic: ajustar / 1:1",
        "DUPLICATE_OVERWRITE": "Sobrescribir",
        "DUPLICATE_OVERWRITE_TOOLTIP": "Renombra la imagen seleccionada con el nombre de la "
        "otra, sustituyéndola",
        "DUPLICATE_OVERWRITE_CONFIRM_TITLE": "Confirmar sobrescritura",
        "DUPLICATE_OVERWRITE_CONFIRM_TEXT": "La imagen:\n{source}\nse renombrará como:\n"
        "{target}\nsustituyendo al fichero existente, que se moverá antes a la papelera.\n\n"
        "¿Continuar?",
        "DUPLICATE_OVERWRITE_CONFIRM_EXT_NOTE": "Nota: las extensiones difieren. El fichero "
        "final será:\n{final}",
        "DUPLICATE_OVERWRITE_NO_SELECTION": "Ambas imágenes deben existir para sobrescribir.",
        "DUPLICATE_OVERWRITE_ERROR": "No se pudo sobrescribir la imagen: {error}",
        "DUPLICATE_OVERLAY_TOP_LEGEND": "Superior: {name}",
        "DUPLICATE_OVERLAY_BOTTOM_LEGEND": "Inferior: {name}",
        "DUPLICATE_OVERLAY_FIT_1_1": "Ajustar 1:1",
        "DUPLICATE_LINK_PANES_TOOLTIP": "Sincroniza zoom y desplazamiento (solo Lado a lado)",
        "DUPLICATE_SIZE_LABEL": "Tamaño: {size}",
        "DUPLICATE_RESOLUTION_LABEL": "Resolución: {width}x{height}",
        "VIEWER_MENU_LINK_PANES": "Vincular Paneles",
        "DUPLICATE_OPEN_COMPARISON": "Abrir Comparación",
        "DUPLICATE_LIST_HEADER": "Parejas Duplicadas",
        "DUPLICATE_COL_TYPE": "Tipo",
        "DUPLICATE_COL_HASH": "% Hash",
        "DUPLICATE_COL_AI": "% IA",
        "DUPLICATE_TYPE_BOTH": "Ambos",
        "DUPLICATE_TYPE_HASH": "Duplicado",
        "DUPLICATE_TYPE_AI": "Similar",
        "DUPLICATE_TYPE_MISSING": "—",
        "DUPLICATE_FILTER_ALL": "Mostrar todos",
        "DUPLICATE_FILTER_DUPLICATES": "Solo duplicados",
        "DUPLICATE_FILTER_SIMILAR": "Solo similares",
        "DUPLICATE_FILTER_BOTH": "Confirmados por ambos",
        "DUPLICATE_MSG_AI_EMBEDDING": "Generando vectores IA {current}/{total}",
        "DUPLICATE_MSG_AI_SEARCH": "Buscando imágenes similares...",
        "DUPLICATE_AI_OVERWRITE_DISABLED_TOOLTIP": "Sobrescribir solo está disponible "
        "para duplicados (hay % de hash). Las imágenes similares pueden diferir.",
        "IGNORED_DATE": "Fecha Ignorado",
        "SETTINGS_GROUP_SCANNER": "Escáner",
        "SETTINGS_GROUP_AREAS": 'Regiones',
        "SETTINGS_GROUP_REGIONS": "Regiones",
        "SETTINGS_GROUP_THUMBNAILS": "Miniaturas",
        "SETTINGS_GROUP_VIEWER": "Visor de Imágenes",
        "SETTINGS_GROUP_TAGS": "Etiquetas",
        "SETTINGS_VISIBLE_TAGS_TAB": "Etiquetas visibles",
        "SETTINGS_VISIBLE_TAGS_DESCRIPTION": "Usa una expresión regular por línea. "
        "Si hay lista blanca, solo se incluyen sus coincidencias; las coincidencias "
        "de la lista negra siempre se excluyen. Se compara la ruta jerárquica completa. "
        "Si se oculta una etiqueta padre, también se ocultan sus descendientes. "
        "Las etiquetas usadas nunca se filtran.",
        "SETTINGS_VISIBLE_TAGS_WHITELIST_LABEL": "Lista blanca (incluir coincidencias):",
        "SETTINGS_VISIBLE_TAGS_BLACKLIST_LABEL": "Lista negra (excluir coincidencias):",
        "SETTINGS_VISIBLE_TAGS_WHITELIST_TOOLTIP": "Déjala vacía para incluir todas "
        "las etiquetas. Introduce una expresión regular por línea.",
        "SETTINGS_VISIBLE_TAGS_BLACKLIST_TOOLTIP": "Déjala vacía para no excluir "
        "ninguna etiqueta. Introduce una expresión regular por línea.",
        "SETTINGS_VISIBLE_TAGS_INVALID_TITLE": "Expresión regular no válida",
        "SETTINGS_VISIBLE_TAGS_INVALID_TEXT": "Expresión regular no válida '{}':\n{}",
        "SETTINGS_PERSON_TAGS_LABEL": "Etiquetas de persona:",
        "SETTINGS_FACE_ENGINE_LABEL": "Motor de detección de caras:",
        "SETTINGS_FACE_COLOR_LABEL": "Color del recuadro de cara:",
        "SETTINGS_MRU_TAGS_COUNT_LABEL": "Máximo número de etiquetas recientes:",
        "SETTINGS_PET_TAGS_LABEL": "Etiquetas de mascota:",
        "SETTINGS_PET_ENGINE_LABEL": "Motor de detección de mascotas:",
        "SETTINGS_PET_COLOR_LABEL": "Color del recuadro de mascota:",
        "SETTINGS_PET_HISTORY_COUNT_LABEL": "Máximo historial de mascotas:",
        "SETTINGS_PET_TAGS_TOOLTIP": "Etiquetas raíz para mascotas, "
        "separadas por comas. Solo etiquetas de primer nivel, sin '/'.",
        "SETTINGS_PET_ENGINE_TOOLTIP": "Librería utilizada para la detección de "
        "mascotas.",
        "SETTINGS_PET_COLOR_TOOLTIP": "Color del cuadro delimitador dibujado "
        "alrededor de las mascotas detectadas.",
        "SETTINGS_PET_HISTORY_TOOLTIP": "Número máximo de nombres de mascotas "
        "usados recientemente para recordar.",
        "TYPE_FACE": "Cara",
        "TYPE_PET": "Mascota",
        "TYPE_BODY": "Cuerpo",
        "TYPE_OBJECT": "Objeto",
        "TYPE_LANDMARK": "Lugar",
        "SETTINGS_BODY_TAGS_LABEL": "Etiquetas de cuerpo:",
        "SETTINGS_BODY_ENGINE_LABEL": "Motor de detección de cuerpos:",
        "SETTINGS_BODY_COLOR_LABEL": "Color del recuadro de cuerpo:",
        "SETTINGS_BODY_HISTORY_COUNT_LABEL": "Máximo historial de cuerpos:",
        "SETTINGS_BODY_TAGS_TOOLTIP": "Etiquetas raíz para cuerpos, "
        "separadas por comas. Solo etiquetas de primer nivel, sin '/'.",
        "SETTINGS_BODY_ENGINE_TOOLTIP": "Librería utilizada para la detección de "
        "cuerpos.",
        "SETTINGS_BODY_COLOR_TOOLTIP": "Color del cuadro delimitador dibujado "
        "alrededor de los cuerpos detectados.",
        "SETTINGS_BODY_HISTORY_TOOLTIP": "Número máximo de nombres de cuerpos "
        "usados recientemente para recordar.",
        "SETTINGS_OBJECT_TAGS_LABEL": "Etiquetas de objeto:",
        "SETTINGS_OBJECT_ENGINE_LABEL": "Motor de detección de objetos:",
        "SETTINGS_OBJECT_COLOR_LABEL": "Color del recuadro de objeto:",
        "SETTINGS_OBJECT_HISTORY_COUNT_LABEL": "Máximo historial de objetos:",
        "SETTINGS_OBJECT_TAGS_TOOLTIP": "Etiquetas raíz para objetos, "
        "separadas por comas. Solo etiquetas de primer nivel, sin '/'.",
        "SETTINGS_OBJECT_ENGINE_TOOLTIP": "Librería utilizada para la detección "
        "de objetos.",
        "SETTINGS_OBJECT_COLOR_TOOLTIP": "Color del cuadro delimitador dibujado "
        "alrededor de los objetos.",
        "SETTINGS_OBJECT_HISTORY_TOOLTIP": "Número máximo de nombres de objetos "
        "usados recientemente para recordar.",
        "SETTINGS_LANDMARK_TAGS_LABEL": "Etiquetas de lugar:",
        "SETTINGS_LANDMARK_ENGINE_LABEL": "Motor de detección de lugares:",
        "SETTINGS_LANDMARK_COLOR_LABEL": "Color del recuadro de lugar:",
        "SETTINGS_LANDMARK_HISTORY_COUNT_LABEL": "Máximo historial de lugares:",
        "SETTINGS_LANDMARK_TAGS_TOOLTIP": "Etiquetas raíz para lugares/monumentos, "
        "separadas por comas. Solo etiquetas de primer nivel, sin '/'.",
        "SETTINGS_LANDMARK_ENGINE_TOOLTIP": "Librería utilizada para la detección "
        "de lugares.",
        "SETTINGS_LANDMARK_COLOR_TOOLTIP": "Color del cuadro delimitador dibujado "
        "alrededor de los lugares.",
        "SETTINGS_LANDMARK_HISTORY_TOOLTIP": "Número máximo de nombres de lugares "
        "usados recientemente para recordar.",
        "SETTINGS_PATH_NOT_FOUND_WARNING": "Advertencia: La ruta no existe o "
        "no es un directorio: {}",
        "SETTINGS_USE_LAST_NAME_LABEL": "Usar último nombre por defecto",
        "SETTINGS_USE_LAST_NAME_TOOLTIP": "Rellena automáticamente la ventana de "
        "asignación con el último nombre utilizado.",
        "SETTINGS_PERSON_RECOGNITION_ENABLE_LABEL": "Activar reconocimiento de personas",
        "SETTINGS_UNRECOGNIZED_PERSON_TAG_LABEL": "Tag persona no reconocida:",
        "SETTINGS_UNRECOGNIZED_PERSON_ACTION_LABEL": "Acción persona no reconocida:",
        "SETTINGS_UNRECOGNIZED_ACTION_ASK": "Preguntar",
        "SETTINGS_UNRECOGNIZED_ACTION_ASSIGN": "Asignar tag persona no reconocida",

        "SETTINGS_FACE_HISTORY_COUNT_LABEL": "Máximo historial de caras:",
        "SETTINGS_THUMBS_REFRESH_LABEL": "Intervalo refresco miniaturas (ms):",
        "SETTINGS_THUMBS_BG_COLOR_LABEL": "Color de fondo de miniaturas:",
        "SETTINGS_THUMBS_FILENAME_COLOR_LABEL": "Color del nombre de fichero:",
        "SETTINGS_THUMBS_TAGS_COLOR_LABEL": "Color de etiquetas de miniaturas:",
        "SETTINGS_THUMBS_RATING_COLOR_LABEL": "Color de valoración de miniaturas:",
        "SETTINGS_THUMBS_FILENAME_FONT_SIZE_LABEL": "Tamaño de fuente del nombre de "
        "fichero:",
        "SETTINGS_SCAN_THREADS_LABEL": "Hilos de generación:",
        "SETTINGS_SCAN_THREADS_TOOLTIP": "Número máximo de hilos simultaneos para "
        "generar miniaturas.",
        "SETTINGS_THUMBS_TAGS_FONT_SIZE_LABEL": "Tamaño de fuente de las etiquetas:",
        "SETTINGS_SCAN_MAX_LEVEL_LABEL": "Nivel Máximo de Escaneo:",
        "SETTINGS_SCAN_BATCH_SIZE_LABEL": "Tamaño de Lote de Escaneo:",
        "SETTINGS_SCANNER_SEARCH_ENGINE_LABEL": "Motor de búsqueda de archivos:",
        "SETTINGS_SCANNER_SEARCH_ENGINE_TOOLTIP": "Motor a usar para buscar archivos. "
        "'Bagheera' usa la librería de BagheeraSearch. 'Baloo' usa el commando "
        "'baloosearch'",
        "SETTINGS_SCAN_MAX_LEVEL_TOOLTIP": "Profundidad máxima de directorio para "
        "escanear recursivamente.",
        "SETTINGS_SCAN_BATCH_SIZE_TOOLTIP": "Número de imágenes a cargar en cada lote.",
        "SETTINGS_SCAN_HIDDEN_DIRS_LABEL": "Escanear directorios ocultos",
        "SETTINGS_SCAN_HIDDEN_DIRS_TOOLTIP": "Si está activado, los directorios cuyo "
        "nombre comienza con '.' serán explorados y mostrados durante el escaneo.",
        "SETTINGS_SCAN_HIDDEN_FILES_LABEL": "Escanear ficheros ocultos",
        "SETTINGS_SCAN_HIDDEN_FILES_TOOLTIP": "Si está activado, los ficheros cuyo "
        "nombre comienza con '.' serán incluidos en los resultados del escaneo.",
        "SETTINGS_PERSON_TAGS_TOOLTIP": "Etiquetas raíz para personas, "
        "separadas por comas. Solo etiquetas de primer nivel, sin '/'.",
        "SETTINGS_FACE_ENGINE_TOOLTIP": "Librería utilizada para la detección de "
        "rostros (se recomienda MediaPipe).",
        "SETTINGS_FACE_COLOR_TOOLTIP": "Color del cuadro delimitador dibujado "
        "alrededor de los rostros detectados.",
        "SETTINGS_MRU_TAGS_TOOLTIP": "Número máximo de etiquetas usadas recientemente "
        "para recordar.",
        "SETTINGS_FACE_HISTORY_TOOLTIP": "Número máximo de nombres de rostros usados "
        "recientemente para recordar.",
        "SETTINGS_THUMBS_REFRESH_TOOLTIP": "Retraso en milisegundos antes de "
        "actualizar las miniaturas tras redimensionar.",
        "SETTINGS_THUMBS_BG_COLOR_TOOLTIP": "Color de fondo de la vista de cuadrícula "
        "de miniaturas.",
        "SETTINGS_THUMBS_FILENAME_COLOR_TOOLTIP": "Color de fuente para nombres de "
        "archivo en miniaturas.",
        "SETTINGS_THUMBS_TAGS_COLOR_TOOLTIP": "Color de fuente para etiquetas en "
        "miniaturas.",
        "SETTINGS_THUMBS_RATING_COLOR_TOOLTIP": "Color para las estrellas de "
        "valoración en miniaturas.",
        "SETTINGS_THUMBS_FILENAME_FONT_SIZE_TOOLTIP": "Tamaño de fuente para nombres "
        "de archivo en miniaturas.",
        "SETTINGS_THUMBS_TAGS_FONT_SIZE_TOOLTIP": "Tamaño de fuente para etiquetas en "
        "miniaturas.",
        "SETTINGS_THUMBS_FILENAME_LINES_LABEL": "Líneas para nombre de archivo:",
        "SETTINGS_THUMBS_FILENAME_LINES_TOOLTIP": "Número de líneas para el nombre del "
        "archivo debajo de la miniatura.",
        "SETTINGS_THUMBS_FOLDER_NAME_LINES_LABEL": "Líneas para nombre de carpeta:",
        "SETTINGS_THUMBS_FOLDER_NAME_LINES_TOOLTIP": "Número de líneas para el "
        "nombre de la carpeta debajo de las miniaturas de carpeta.",
        "SETTINGS_THUMBS_TAGS_LINES_LABEL": "Líneas para etiquetas:",
        "SETTINGS_THUMBS_TOOLTIP_BG_COLOR_LABEL": "Color de fondo del tooltip:",
        "SETTINGS_THUMBS_TOOLTIP_FG_COLOR_LABEL": "Color de texto del tooltip:",
        "SETTINGS_THUMBS_TOOLTIP_FG_COLOR_TOOLTIP": "Color del texto para los tooltips "
        "en las miniaturas.",
        "SETTINGS_THUMBS_TOOLTIP_BG_COLOR_TOOLTIP": "Color de fondo para los tooltips "
        "en las miniaturas.",
        "SETTINGS_THUMBS_TAGS_LINES_TOOLTIP": "Número de líneas para el texto de las "
        "etiquetas debajo de la miniatura.",
        "SETTINGS_THUMBS_SHOW_FILENAME_LABEL": "Mostrar nombre de archivo",
        "SETTINGS_THUMBS_SHOW_RATING_LABEL": "Mostrar valoración",
        "SETTINGS_THUMBS_SHOW_TAGS_LABEL": "Mostrar etiquetas",
        "SETTINGS_THUMBS_SHOW_TIMELINE_LABEL": "Mostrar línea de tiempo de grupos",
        "SETTINGS_THUMBS_SHOW_TIMELINE_TOOLTIP": "Mostrar u ocultar la línea de tiempo "
        "de los grupos de miniaturas.",
        "SETTINGS_THUMBS_SHOW_FILENAME_TOOLTIP": "Mostrar u ocultar el nombre del "
        "archivo debajo de la miniatura.",
        "SETTINGS_THUMBS_SHOW_RATING_TOOLTIP": "Mostrar u ocultar las estrellas de "
        "valoración debajo de la miniatura.",
        "SETTINGS_THUMBS_SHOW_TAGS_TOOLTIP": "Mostrar u ocultar las etiquetas debajo "
        "de la miniatura.",
        "SETTINGS_VIEWER_WHEEL_SPEED_LABEL": "Velocidad de la rueda del ratón en el "
        "visor:",
        "SETTINGS_VIEWER_AUTO_RESIZE_LABEL": "Redimensionar ventana automáticamente",
        "SETTINGS_VIEWER_AUTO_RESIZE_TOOLTIP": "Redimensiona la ventana "
        "automáticamente "
        "al hacer zoom o cambiar de imagen para ajustarse al contenido.",
        "SETTINGS_VIEWER_WHEEL_SPEED_TOOLTIP": "Ajusta la velocidad con la que la "
        "rueda del ratón cambia de imagen en el visor.",
        "SETTINGS_DOWNLOAD_MEDIAPIPE_MODEL": "Descargar Modelo",
        "SETTINGS_DOWNLOAD_MEDIAPIPE_MODEL_TOOLTIP": "Descarga el archivo de modelo "
        "necesario para la detección de caras con MediaPipe.",
        "MEDIAPIPE_DOWNLOADING_TITLE": "Descargando Modelo",
        "MEDIAPIPE_DOWNLOADING_TEXT": "Descargando el modelo de detección de caras de "
        "MediaPipe...",
        "MEDIAPIPE_DOWNLOAD_SUCCESS_TITLE": "Descarga Completa",
        "MEDIAPIPE_DOWNLOAD_SUCCESS_TEXT": "El modelo de MediaPipe se ha descargado "
        "correctamente.",
        "MEDIAPIPE_DOWNLOAD_ERROR_TITLE": "Error de Descarga",
        "MEDIAPIPE_DOWNLOAD_ERROR_TEXT": "Fallo al descargar el modelo de MediaPipe: "
        "{}",
        "MENU_VIEWER_SETTINGS": "Opciones del Visor",
        "VIEWER_MENU_COMPARE": "Modo Comparación",
        "MENU_FILMSTRIP_POSITION": "Posición de la Tira de Imágenes",
        "FILMSTRIP_BOTTOM": "Abajo",
        "FILMSTRIP_LEFT": "Izquierda",
        "FILMSTRIP_TOP": "Arriba",
        "FILMSTRIP_RIGHT": "Derecha",
        "FILMSTRIP_POS_CHANGED_INFO": "La nueva posición de la tira de imágenes se "
        "aplicará a los nuevos visores que se abran.",
        "SAVE_CROP_TITLE": "Guardar Imagen Recortada",
        "COMPARE_LINKED": " [Vinculado]",
        "COMPARE_UNLINKED": " [Desvinculado]",
        "CROP_INDICATOR": " [RECORTE]",
        "OPEN_WITH_OTHER": "Abrir con otra aplicación...",
        "COLLAPSE_EXPAND_GROUP": "Contraer/Expandir Grupo",
        "PREVIOUS_GROUP": "Grupo anterior",
        "NEXT_GROUP": "Grupo siguiente",
        "SEARCH_PREVIOUS": "Búsqueda anterior",
        "SEARCH_NEXT": "Búsqueda siguiente",
        "SEARCH_REFRESH": "Refrescar búsqueda actual",
        "MENU_TOGGLE_MAIN_WINDOW": "Mostrar/Ocultar ventana principal",
        "LOADING_DATA": "Cargando datos...",
        "SETTINGS_PLACEHOLDER_TAGS": "etiqueta1, etiqueta2, carpeta/etiqueta",
        "SETTINGS_PLACEHOLDER_ROOT_TAGS": "etiqueta1, etiqueta2",
        "THUMBNAILS_GENERATE_PROGRESS": "Generando miniaturas de {}px: {}/{}",
        "THUMBNAILS_REGENERATE_PROGRESS": "Regenerando miniatura: {}/{}",
        "MENU_SHOW_SHORTCUTS": "Configurar Atajos de Teclado...",
        "SHORTCUTS_TITLE": "Atajos de Teclado",
        "SHORTCUTS_ACTION": "Acción",
        "SHORTCUTS_KEY": "Atajo",
        "CLOSE": "Cerrar",
        "SHORTCUT_EDIT_TITLE": "Cambiar Atajo",
        "SHORTCUT_EDIT_LABEL": "Nuevo atajo para '{}'",
        "SHORTCUT_CONFLICT_TITLE": "Conflicto de Atajos",
        "SHORTCUT_CONFLICT_TEXT": "El atajo '{}' ya está asignado a '{}'.",
        "SHORTCUT_OVERRIDE_QUESTION": "¿Deseas sobrescribirlo?",
        "SHORTCUT_SEARCH_PLACEHOLDER": "Buscar atajos...",
        "CACHE_CLEANING": "Limpiando caché...",
        "CACHE_CLEANED": "Caché limpiada. Se eliminaron {} entradas inválidas.",
        "CACHE_CLEARED": "Caché de miniaturas limpiada.",
        "CONFIRM_CLEAR_CACHE_TITLE": "Confirmar Limpieza de Caché",
        "CONFIRM_CLEAR_CACHE_TEXT": "¿Seguro que quieres eliminar permanentemente toda "
        "la caché de miniaturas?",
        "CONFIRM_CLEAR_CACHE_INFO": "Esto eliminará todas las miniaturas cacheadas de "
        "la memoria y el disco. Se regenerarán mientras navegas, lo que puede ser "
        "lento. Esta acción no se puede deshacer.",
        "CONFIRM_DELETE_TITLE": "Confirmar Borrado Permanente",
        "CONFIRM_DELETE_TEXT": "¿Deseas eliminar permanentemente esta imagen?",
        "CONFIRM_DELETE_INFO": "Archivo: {}\n\nEsta acción NO se puede deshacer.",
        "SYSTEM_ERROR": "Error de Sistema",
        "ERROR_DELETING_FILE": "Error al intentar borrar el archivo:\n{}",
        "RENAME_FILE_TITLE": "Renombrar Archivo",
        "RENAME_FILE_TEXT": "Nuevo nombre para '{}':",
        "RENAME_EMPTY_NAME": "El nombre del archivo no puede estar vacío.",
        "RENAME_ERROR_TITLE": "Error al Renombrar",
        "RENAME_ERROR_EXISTS": "El archivo '{}' ya existe.",
        "FILE_RENAMED": "Archivo renombrado a {}",
        "ERROR_RENAME": "No se pudo renombrar el archivo: {}",
        "ERROR_JPEG_METADATA_LIMIT": "Límite de metadatos excedido para '{}'. Este "
        "archivo JPEG ya tiene demasiados metadatos (XMP) para guardar más.",
        "MAIN_DOCK_TITLE": "Panel principal",
        "LAYOUTS_TAB": "Diseños",
        "LAYOUTS_TABLE_HEADER": ["Nombre", "Última Modificación"],
        "SAVE_LAYOUT_TITLE": "Guardar Diseño",
        "SAVE_LAYOUT_TEXT": "Introduce un nombre para el diseño:",
        "LAYOUT_NAME_REQUIRED": "Es necesario indicar un nombre para el diseño.",
        "LAYOUT_EXISTS_TITLE": "El diseño ya existe",
        "LAYOUT_EXISTS_TEXT": "¿Deseas sobreescribir el diseño \"{}\"?",
        "LAYOUT_EXISTS_INFO": "Esta acción NO se puede deshacer.",
        "LAYOUT_SAVED": "Diseño '{0}' guardado.",
        "ERROR_SAVING_LAYOUT": "No se pudo guardar el diseño: {}",
        "LOAD_LAYOUT_TITLE": "Cargar Diseño",
        "NO_LAYOUTS_FOUND": "No se encontraron diseños guardados.",
        "SELECT_LAYOUT": "Seleccionar diseño:",
        "LAYOUT_SORT_BY": "Ordenar por:",
        "LAYOUT_SORT_LAST_USED": "Último uso",
        "LAYOUT_SORT_NAME": "Nombre",
        "LAYOUT_SORT_CREATED": "Fecha de creación",
        "LAYOUT_SORT_ORDER": "Orden:",
        "LAYOUT_SORT_ASCENDING": "Ascendente",
        "LAYOUT_SORT_DESCENDING": "Descendente",
        "LAYOUT_SELECTION_HEADERS": ["Nombre", "Último uso", "Creado"],
        "ERROR_RECORDING_LAYOUT_USAGE": "No se pudo actualizar la fecha de uso del diseño: {}",
        "LAYOUT_RESTORED": "Diseño restaurado.",
        "ERROR_LOADING_LAYOUT_TITLE": "{}: Error",
        "ERROR_LOADING_LAYOUT_TEXT": "Fallo al cargar el archivo de diseño:\n\"{}\"",
        "RENAME_LAYOUT_TITLE": "Renombrar Diseño",
        "RENAME_LAYOUT_TEXT": "Nuevo Nombre:",
        "COPY_LAYOUT_TITLE": "Copiar Diseño",
        "COPY_LAYOUT_TEXT": "Nuevo Nombre:",
        "LAYOUT_ALREADY_EXISTS": "El diseño ya existe.",
        "CONFIRM_DELETE_LAYOUT_TITLE": "Confirmar Eliminación",
        "CONFIRM_DELETE_LAYOUT_TEXT": "¿Eliminar el diseño '{}'?",
        "INFO_TAB": "Información",
        "INFO_RATING_LABEL": "Puntuación:",
        "INFO_COMMENT_LABEL": "Comentario:",
        "INFO_VALUES_DIFFER": "Los archivos seleccionados tienen valores diferentes.",
        "COMMENT_APPLY_CHANGES": "Aplicar Cambios",
        "ENTER_COMMENT": "Escribe un comentario...",
        "TAGS_TAB": "Etiquetas",
        "TAG_FILTER_TAB": "Filtro",
        "TAG_SEARCH_PLACEHOLDER": "Buscar etiquetas...",
        "TAG_APPLY_CHANGES": "Aplicar Cambios",
        "TAG_USED_TAGS": "⭐ ETIQUETAS USADAS",
        "TAG_ALL_TAGS": "📂 TODAS LAS ETIQUETAS",
        "TAG_NEW_TAG_TITLE": "Nueva Etiqueta",
        "SEARCH_BY_TAG": "Buscar por esta etiqueta",
        "SEARCH_BY_TAG_ON_NEW_SESSION": "Buscar por esta etiqueta en una nueva sesión",
        "TAG_ADD_TOOLTIP": "Crear una nueva etiqueta",
        "TAG_REFRESH_TOOLTIP": "Refrescar etiquetas disponibles desde el base de datos "
        "de Baloo",
        "TAG_NEW_TAG_TEXT": "Introduce el nombre de la etiqueta (usa / para "
        "jerarquía):",
        "SEARCH_ADD_AND": "Añadir AND esta etiqueta a la búsqueda",
        "SEARCH_ADD_OR": "Añadir OR esta etiqueta a la búsqueda",
        "FILTER_AND": "Y",
        "FILTER_OR": "O",
        "FILTER_INVERT": "Invertir",
        "FILTER_CLEAR": "Limpiar",
        "FILTER_TAG_COLUMN": "Etiqueta",
        "FILTER_NOT_COLUMN": "NO",
        "FILTER_STATS_HIDDEN": "{} elementos ocultos, {} elementos visibles",
        "FILTER_NAME_PLACEHOLDER": "Filtrar por nombre de archivo...",
        "FILTER_EXTENSIONS_TITLE": "Mostrar archivos por extensión",
        "FILTER_NO_EXTENSION": "(sin extensión)",
        "HISTORY_TAB": "Historial",
        "HISTORY_TABLE_HEADER": ["Nombre", "Fecha"],
        "HISTORY_BTN_CLEAR_ALL_TOOLTIP": "Limpiar Todo",
        "HISTORY_BTN_DELETE_SELECTED_TOOLTIP": "Eliminar Seleccionados",
        "HISTORY_BTN_DELETE_OLDER_TOOLTIP": "Eliminar Antiguos",
        "HISTORY_CLEAR_ALL_TITLE": "Confirmar",
        "HISTORY_CLEAR_ALL_TEXT": "¿Limpiar todo el historial?",
        "MAPS_TAB": "Mapas",
        "MAP_NO_SELECTION": "Ninguna foto seleccionada.",
        "MAP_NO_GPS": "Ninguna foto seleccionada tiene datos GPS.",
        "MAP_LOAD_FAILED": "No se pudo cargar el mapa. Comprueba tu conexión a Internet.",
        "MAP_OPEN_GOOGLEMAPS": "",
        "MAP_OPEN_GOOGLEMAPS_TOOLTIP": "Abrir en Google Maps",
        "MAP_SET_LOCATION": "",
        "MAP_SET_LOCATION_TOOLTIP": "Establecer / editar ubicación",
        "MAP_COPY_LOCATION": "",
        "MAP_COPY_LOCATION_TOOLTIP": "Copiar una ubicación seleccionada a otras fotos",
        "MAP_CLEAR_LOCATION": "",
        "MAP_CLEAR_LOCATION_TOOLTIP": "Eliminar ubicación GPS",
        "MAP_SELECT_GOOGLE_LOCATION_TITLE": "Elegir ubicación",
        "MAP_SELECT_GOOGLE_LOCATION_PROMPT": "Elige la ubicación de la foto que quieres abrir en Google Maps:",
        "MAP_COPY_LOCATION_TITLE": "Copiar ubicación",
        "MAP_COPY_LOCATION_PROMPT": "Elige la ubicación que quieres copiar:",
        "MAP_COPY_LOCATION_ALL": "Todas las fotos seleccionadas ({})",
        "MAP_COPY_LOCATION_UNGEOLOCATED": "Sólo las fotos sin ubicación ({})",
        "MAP_COPY_LOCATION_DONE": "Ubicación copiada a {} foto(s).",
        "MAP_LOCATION_ASSIGNED": "Ubicación asignada a {} foto(s).",
        "MAP_COORDINATES_PLACEHOLDER": "Coordenadas, Plus Code o nombre de un lugar",
        "MAP_GO_TO_COORDINATES_TOOLTIP": "Centrar el mapa en estas coordenadas",
        "MAP_INVALID_COORDINATES": "No se encontraron coordenadas ni un lugar.",
        "MAP_SEARCHING": "Buscando ubicación…",
        "MAP_SEARCH_NOT_FOUND": "No se encontró ninguna ubicación.",
        "MAP_SEARCH_ERROR": "Falló la búsqueda de la ubicación: {}",
        "MAP_SEARCH_COORDINATE": "Coordenadas buscadas — {:.6f}, {:.6f}",
        "MAP_WEBENGINE_MISSING": "El mapa requiere PySide6-WebEngine (QtWebEngineWidgets).",
        "MAP_GPS_WRITE_ERROR": "No se pudo escribir datos GPS: {}",
        "MAP_GPS_READ_ERROR": "No se pudo leer datos GPS.",
        "MAP_CLICK_TO_SET": "Haz clic en el mapa para establecer la ubicación.",
        "MAP_EDITING_LOCATION": "Editando ubicación — clic para confirmar, clic derecho para cancelar.",
        "MAP_UNGEOLOCATED": "Fotos sin GPS ({}):",
        "PROPERTIES_TITLE": "Propiedades",
        "PROPERTIES_GENERAL_TAB": "General",
        "PROPERTIES_METADATA_TAB": "Metadatos",
        "PROPERTIES_EXIF_TAB": "EXIF",
        "PROPERTIES_FILENAME": "Nombre de Archivo:",
        "PROPERTIES_LOCATION": "Ubicación:",
        "PROPERTIES_SIZE": "Tamaño:",
        "PROPERTIES_CREATED": "Creado:",
        "PROPERTIES_MODIFIED": "Modificado:",
        "PROPERTIES_ASSIGN_EXIV_DATE": "Assign exiv date",
        "PROPERTIES_DIMENSIONS": "Dimensiones:",
        "PROPERTIES_FORMAT": "Formato:",
        "PROPERTIES_MEGAPIXELS": "Megapíxeles:",
        "PROPERTIES_COLOR_DEPTH": "Profundidad de color:",
        "BITS": "bits",
        "PROPERTIES_TABLE_HEADER": ["Propiedad", "Valor"],
        "PROPERTIES_ADD_ATTR": "Añadir Atributo",
        "PROPERTIES_ADD_ATTR_NAME": "Nombre del Atributo (ej. user.comment):",
        "PROPERTIES_DELETE_ALL": "Borrar Todo",
        "PROPERTIES_ADD_ATTR_VALUE": "Valor para {}:",
        "PROPERTIES_ERROR_SET_ATTR": "Fallo al establecer xattr: {}",
        "PROPERTIES_ERROR_ADD_ATTR": "Fallo al añadir xattr: {}",
        "PROPERTIES_DELETE_ATTR": "Eliminar Atributo",
        "PROPERTIES_ERROR_DELETE_ATTR": "Fallo al eliminar xattr: {}",
        "EXIV2_NOT_INSTALLED": "Librería exiv2 no instalada. Instale python exiv2.",
        "NO_METADATA_FOUND": "No se encontraron metadatos (EXIF/XMP/IPTC).",
        "VIEWER_MENU_SLIDESHOW": "Presentación",
        "VIEWER_MENU_STOP_SLIDESHOW": "Detener Presentación",
        "VIEWER_MENU_START_SLIDESHOW": "Iniciar Presentación",
        "VIEWER_MENU_START_REVERSE_SLIDESHOW": "Iniciar Presentación Inversa",
        "VIEWER_MENU_STOP_REVERSE_SLIDESHOW": "Detener Presentación Inversa",
        "VIEWER_MENU_SET_INTERVAL": "Establecer Intervalo...",
        "VIEWER_MENU_ROTATE": "Rotar",
        "VIEWER_MENU_ROTATE_LEFT": "Izquierda",
        "VIEWER_MENU_ROTATE_RIGHT": "Derecha",
        "VIEWER_MENU_EXIT_FULLSCREEN": "Salir de Pantalla Completa",
        "VIEWER_MENU_ENTER_FULLSCREEN": "Pantalla Completa",
        "VIEWER_MENU_RENAME": "Renombrar",
        "VIEWER_MENU_FIT_SCREEN": "Ajustar a Pantalla / Tamaño Real",
        "VIEWER_MENU_SHOW_FILMSTRIP": "Mostrar Tira de Imágenes",
        "VIEWER_MENU_FLIP": "Voltear",
        "VIEWER_MENU_FLIP_H": "Horizontal",
        "VIEWER_MENU_PAUSE_ANIMATION": "Pausar Animación",
        "VIEWER_MENU_RESUME_ANIMATION": "Reanudar Animación",
        "VIEWER_MENU_FLIP_V": "Vertical",
        "VIEWER_MENU_SHOW_STATUSBAR": "Mostrar Barra de Estado",
        "VIEWER_MENU_TAGS": "Etiquetas rápidas",
        "VIEWER_MENU_RATING": "Valoración",
        "DELETE_RATING": "Eliminar valoración",
        "VIEWER_MENU_CROP": "Modo Recorte",
        "VIEWER_MENU_SAVE_CROP": "Guardar Selección...",
        "VIEWER_MENU_COPY_PATH": "Copiar Ruta del Archivo",
        "VIEWER_MENU_COPY_IMAGE": "Copiar Imagen al Portapapeles",
        "VIEWER_MENU_DETECT_AREAS": "Gestión de regiones",
        "VIEWER_MENU_DETECT_FACES": "Detectar caras",
        "VIEWER_MENU_DETECT_PETS": "Detectar mascotas",
        "VIEWER_MENU_ADD_FACE": "Añadir cara",
        "VIEWER_MENU_ADD_PET": "Añadir mascota",
        "VIEWER_MENU_ADD_BODY": "Añadir cuerpo",
        "VIEWER_MENU_ADD_OBJECT": "Añadir objeto",
        "VIEWER_MENU_ADD_LANDMARK": "Añadir lugar",
        "VIEWER_MENU_MANIPULATE": "Manipular vista",
        "VIEWER_MENU_ZOOM": "Zoom",
        "VIEWER_MENU_ZOOM_IN": "Acercar",
        "VIEWER_MENU_ZOOM_OUT": "Alejar",
        "VIEWER_MENU_COMPARE": "Modo Comparación",
        "VIEWER_MENU_COMPARE_1": "Vista Única",
        "VIEWER_MENU_COMPARE_2": "2 Imágenes",
        "VIEWER_MENU_COMPARE_4": "4 Imágenes",
        "VIEWER_MENU_LINK_PANES": "Vincular Paneles",
        "SAVE_CROP_TITLE": "Guardar Imagen Recortada",
        "SAVE_CROP_FILTER": "Imágenes (*.jpg *.jpeg *.png *.bmp *.webp)",
        "SLIDESHOW_INTERVAL_TITLE": "Intervalo de Presentación",
        "SLIDESHOW_INTERVAL_TEXT": "Segundos:",
        "CONTEXT_MENU_VIEW": "Ver",
        "CONTEXT_MENU_OPEN": "Abrir",
        "CONTEXT_MENU_OPEN_SEARCH_LOCATION": "Abrir y buscar en ubicación",
        "CONTEXT_MENU_OPEN_DEFAULT_APP": "Abrir ubicación con Dolphin",
        "CONTEXT_MENU_OPEN_WITH_DOLPHIN": "Abrir con Dolphin",
        "REVERSE_IMAGE_SEARCH": "Búsqueda inversa de imágenes",
        "REVERSE_IMAGE_SEARCH_ALL": "Todos los disponibles",
        "REVERSE_IMAGE_SEARCH_BING": "Bing",
        "REVERSE_IMAGE_SEARCH_GOOGLE": "Google",
        "REVERSE_IMAGE_SEARCH_TINEYE": "TinEye",
        "REVERSE_IMAGE_SEARCH_YANDEX": "Yandex",
        "WIKIPEDIA_SEARCHING": "Buscando…",
        "MAP_READING_GPS": "Leyendo datos GPS…",
        "DONT_ASK_AGAIN": "No volver a preguntar",
        "REVERSE_IMAGE_SEARCH_CONFIRM": "La imagen se subirá a un alojamiento temporal público (uguu.se) para que los buscadores puedan leerla. ¿Continuar?",
        "CONTEXT_MENU_OPEN_BAGHEERAVIEW": "Abrir ubicación con BagheeraView",
        "CONTEXT_MENU_FULLSCREEN_VIEWER": "Abrir con Visor a Pantalla Completa",
        "CONTEXT_MENU_MOVE_TO": "Mover a...",
        "CONTEXT_MENU_COPY_TO": "Copiar a...",
        "CONTEXT_MENU_ROTATE": "Girar",
        "CONTEXT_MENU_ROTATE_LEFT": "Izquierda",
        "CONTEXT_MENU_ROTATE_RIGHT": "Derecha",
        "CONTEXT_MENU_TRASH": "Mover a la Papelera",
        "CONTEXT_MENU_CLIPBOARD": "Portapapeles",
        "CONTEXT_MENU_COPY_FILE": "Copiar URL del Archivo",
        "CONTEXT_MENU_COPY_DIR": "Copiar Ruta del Directorio",
        "CONTEXT_MENU_PROPERTIES": "Propiedades",
        "CONTEXT_MENU_NO_APPS_FOUND": "No se encontraron aplicaciones",
        "CONTEXT_MENU_REGENERATE": "Regenerar Miniatura",
        "CONTEXT_MENU_ERROR_LISTING_APPS": "Error listando aplicaciones",
        "CONTEXT_MENU_RENAME": "Renombrar...",
        "CONTEXT_MENU_DELETE": "Borrar",
        "CONTEXT_MENU_SELECT_ALL": "Seleccionar Todo",
        "CONTEXT_MENU_SELECT_NONE": "No Seleccionar Nada",
        "CONTEXT_MENU_INVERT_SELECTION": "Invertir Selección",
        "CONFIRM_OVERWRITE_TITLE": "Confirmar Sobrescritura",
        "CONFIRM_OVERWRITE_TEXT": "El archivo ya existe en el destino:\n{}\n\n¿Deseas "
        "sobrescribirlo?",
        "ERROR_MOVE_FILE": "No se pudo mover el archivo: {}",
        "ERROR_COPY_FILE": "No se pudo copiar el archivo: {}",
        "MOVED_TO": "Movido a {}",
        "FS_WATCHER_TOOLTIP": "Monitor de Sistema de Archivos (monitoreando "
        "directorios activos)",
        "COPIED_TO": "Copiado a {}",
        "ERROR_ROTATE_IMAGE": "No se pudo girar la imagen: {}",
        "UNSAFE_IMAGE_MODIFICATION": "No se puede girar o voltear esta imagen "
        "de forma segura. El archivo no se ha modificado:\n{}",
        "ERROR_MODIFY_IMAGE": "No se pudo modificar la imagen de forma segura. "
        "El archivo original no se ha modificado:\n{}",
        "PREPARING_QUERY": "Preparando consulta...",
    },
    "gl": {
        "READY": "Listo",
        "SEARCH": "Buscar",
        "SELECT": "Seleccionar",
        "ERROR": "Erro",
        "FILE_NOT_FOUND": "Ficheiro non atopado",
        "WARNING": "Advertencia",
        "INFO": "Información",
        "LOAD": "Cargar",
        "SAVE": "Gardar",
        "CREATE": "Crear",
        "CANCEL": "Cancelar",
        "ACCEPT": "Aceptar",
        "OVERWRITE": "Sobrescribir",
        "WIKIPEDIA_EXISTING_TEXT": "O editor xa contén texto. Que queres "
        "facer co contido da Wikipedia?",
        "WIKIPEDIA_APPEND": "Engadir",
        "WIKIPEDIA_TITLE": "Selector de artigos da Wikipedia",
        "WIKIPEDIA_SEARCH_PLACEHOLDER": "Introduce a busca...",
        "WIKIPEDIA_LANGUAGES_PLACEHOLDER": "Idiomas (p. ex., en,es,gl,ja,ko,zh)",
        "WIKIPEDIA_SEARCH": "Buscar",
        "WIKIPEDIA_LANGUAGE_COLUMN": "Idioma",
        "WIKIPEDIA_ARTICLE_COLUMN": "Título",
        "WIKIPEDIA_ACCEPT": "Aceptar",
        "WIKIPEDIA_ERROR_LOADING": "Erro ao cargar o resumo do artigo: {}",
        "WIKIPEDIA_TAG_TOOLTIP": "Buscar na Wikipedia a etiqueta actual",
        "TAG_INFO_TITLE": "Información da etiqueta - {}",
        "TAG_INFO_NEW": "Novo",
        "TAG_INFO_SAVE": "Gardar",
        "TAG_INFO_SAVE_AS_TEMPLATE": "Gardar como modelo",
        "TAG_INFO_DELETE": "Borrar",
        "TAG_INFO_DELETE_TAG": "Borrar información da etiqueta",
        "TAG_INFO_DELETE_TEMPLATE": "Borrar modelo",
        "TAG_INFO_FIND": "Buscar",
        "TAG_INFO_EDIT": "Editar",
        "TAG_INFO_WEB_SEARCH": "Buscar na web",
        "TAG_INFO_TEMPLATE_NAME": "Nome do modelo:",
        "TAG_INFO_SELECT_TEMPLATE": "Selecciona un modelo",
        "TAG_INFO_SELECT_TAG": "Selecciona unha etiqueta con información",
        "TAG_INFO_FILTER": "Filtrar etiquetas...",
        "TAG_INFO_CONFIRM_DELETE_TAG": "Borrar a información asociada a '{}'?",
        "TAG_INFO_CONFIRM_DELETE_TEMPLATE": "Borrar o modelo '{}'?",
        "TAG_INFO_CONFIRM_REASSOCIATE": "Substituír a información asociada actualmente a '{}'?",
        "TAG_INFO_CONFIRM_OVERWRITE_TEMPLATE": "Substituír o modelo existente '{}'?",
        "TAG_INFO_UNSAVED_CHANGES": "Hai cambios sen gardar. Gardalos antes de cambiar a asociación?",
        "TAG_INFO_CONFIRM_CLOSE": "A información da etiqueta ten cambios sen gardar. Gardalos antes de pechar?",
        "TAG_INFO_DISCARD": "Descartar",
        "TAG_INFO_SELECT": "Seleccionar",
        "TAG_INFO_YES": "Si",
        "TAG_INFO_NO": "Non",
        "TAG_INFO_TEMPLATE_NAME_REQUIRED": "Introduce un nome para o modelo.",
        "TAG_INFO_BROWSER_ERROR": "Non se puido abrir o navegador web.",
        "TAG_INFO_NO_TEMPLATES": "Non hai modelos dispoñibles",
        "TAG_INFO_NO_MATCHES": "Non hai etiquetas coincidentes",
        "ADD_TAG_TO_QUICK_TAGS": "Engadir etiqueta aos accesos rápidos",
        "REMOVE_TAG_FROM_QUICK_TAGS": "Eliminar etiqueta dos accesos rápidos",
        "QUICK_TAG_ADDED": "Etiqueta '{}' engadida aos accesos rápidos.",
        "QUICK_TAG_REMOVED": "Etiqueta '{}' eliminada dos accesos rápidos.",
        "QUICK_TAG_NOT_FOUND": "A etiqueta '{}' non estaba nos accesos rápidos.",
        "QUICK_TAGS": "Etiquetas rápidas",
        "QUICK_TAG_ADD_TAG": "Engadir etiqueta",
        "RENAME_TAGS_ALL": "Renomear etiqueta en todos os arquivos",
        "RENAME_TAGS_VIEWED": "Renomear etiqueta só nos arquivos visibles",
        "RENAME_TAG_TITLE": "Renomear Etiqueta",
        "RENAME_TAG_LABEL": "Ruta do tag:",
        "RENAME_TAG_ITEMS_COUNT": "Nº de elementos con este tag: {}",
        "BATCH_REGIONS_TITLE": "Rexións",
        "BATCH_REGIONS_SCAN_TITLE": "Buscar persoas e mascotas",
        "BATCH_REGION_LABEL": "Rexión:",
        "BATCH_FACES": "Caras",
        "BATCH_PETS": "Mascotas",
        "BATCH_DISPLAYED_ONLY": "Buscar só nas imaxes mostradas",
        "BATCH_ITEMS_COUNT": "Número de imaxes nas que buscar: {}",
        "BATCH_FORCE_TAG": "Etiqueta forzada:",
        "BATCH_PET_TAG_REQUIRED": "É obrigatorio indicar unha etiqueta para as mascotas.",
        "BATCH_NO_ENGINE": "Non hai un motor ou modelo de detección dispoñible para este tipo de rexión.",
        "BATCH_WRITE_ERROR": "Non se puideron gardar as rexións de {}.",
        "BATCH_EXIV2_REQUIRED": "Precísase a biblioteca exiv2 para gardar rexións.",
        "BATCH_NO_IMAGES": "Non hai imaxes nas que buscar.",
        "RENAME_TAG_PERSON_CONFIRM_TEXT": "Este cambio parcial actualizará "
        "{} rexistro(s) de recoñecemento de persoas de '{}' a '{}'. Tamén "
        "afectará a rexistros fóra dos arquivos seleccionados e pode afectar "
        "ao recoñecemento de persoas. Continuar?",
        "EDIT_TAG_INFO": "Editar a información da etiqueta",
        "COPY": "Copiar",
        "DELETE": "Eliminar",
        "UNKNOWN": "Descoñecido",
        "MENU_LANGUAGE": "Idioma",
        "RESTART_REQUIRED_TITLE": "Requírese Reinicio",
        "RESTART_REQUIRED_TEXT": "O idioma cambiouse a {language}.\nPor favor, "
        "reinicie a aplicación para que os cambios teñan efecto.",
        "SORT_NAME_ASC": "Nome ↑",
        "SORT_NAME_DESC": "Nome ↓",
        "SORT_DATE_ASC": "Data ↑",
        "SORT_DATE_DESC": "Data ↓",
        "VIEW_MODE_FLAT": "Plano",
        "MENU_VIEW_MODE": "Modo de Vista",
        "FILTERED_COUNT": "Filtrados: {}",
        "VIEW_MODE_DAY": "Separar por Día",
        "VIEW_MODE_WEEK": "Separar por Semana",
        "MENU_FIND_SIMILAR": "Buscar imaxes similares",
        "SIMILAR_SEARCH_TITLE": "Imaxes similares a '{}'",
        "SIMILAR_SEARCH_INVALID_SELECTION": "A área seleccionada non contén imaxe.",
        "SIMILAR_SEARCH_ERROR": "Erro ao buscar imaxes similares: {}",
        "SIMILAR_SEARCH_PROGRESS": "Buscando imaxes similares: {} atopadas...",
        "RESCAN": "Buscar de novo",
        "SIMILAR_SEARCH_VISIBLE_ONLY": "Buscar só nas imaxes mostradas",
        "SIMILAR_SEARCH_VISIBLE_ONLY_TOOLTIP": "Se está marcado, a busca "
        "limítase ás imaxes mostradas actualmente na cuadrícula de miniaturas.",
        "VIEW_MODE_MONTH": "Separar por Mes",
        "VIEW_MODE_YEAR": "Separar por Ano",
        "VIEW_MODE_RATING": "Separar por Valoración",
        "FILTERED_ZERO": "Filtrados: 0",
        "VIEW_MODE_FOLDER": "Separar por Cartafol",
        "LOAD_MORE_TOOLTIP": f"Cargar {APP_CONFIG.get('scan_batch_size', 64)} imaxes "
        "máis (Ctrl+D)",
        "LOAD_ALL_TOOLTIP": "Cargar tódalas imaxes (Ctrl+Shift+D)",
        "LOAD_ALL_TOOLTIP_ALT": "Cancelar carga de tódalas imaxes (Ctrl+Shift+D)",
        "CONFIRM_LOAD_ALL_TITLE": "Confirmar carga",
        "CONFIRM_LOAD_ALL_TEXT": "Seguro que queres cargar as {} imaxes "
        "restantes?",
        "DONE_SCAN": "Feito: {} imaxes",
        "LOADING_SCAN": "Cargando... {} / {}",
        "GROUP_HEADER_FORMAT": "{group_name} - {count} imaxes",
        "GROUP_HEADER_FORMAT_SINGULAR": "{group_name} - 1 imaxe",
        "GROUP_BY_WEEK_FORMAT": "{year} - Semana {week}",
        "MONTH_NAMES": (
            "Xaneiro", "Febreiro", "Marzo", "Abril", "Maio", "Xuño",
            "Xullo", "Agosto", "Setembro", "Outubro", "Novembro",
            "Decembro",
        ),
        "GROUP_BY_RATING_FORMAT": "{stars} Estrelas",
        "VIEW_MODE_TAGS_PERSON": "Separar por Persoa",
        "VIEW_MODE_TAGS_PET": "Separar por Mascota",
        "VIEW_MODE_TAGS_BODY": "Separar por Corpo",
        "VIEW_MODE_TAGS_OBJECT": "Separar por Obxecto",
        "VIEW_MODE_TAGS_LANDMARK": "Separar por Lugar",
        "GROUP_BY_TAG_UNCLASSIFIED": "Sen clasificar",
        "SETTINGS_REGION_TAGS_DUPLICATE_TITLE": "Etiqueta raíz duplicada",
        "SETTINGS_REGION_TAGS_DUPLICATE_TEXT": "A etiqueta raíz '{tag}' está en {first} e en {second}. "
        "Unha etiqueta raíz só pode pertencer a un tipo de rexión.",
        "SHUTTING_DOWN": "Pechando...",
        "LOADED_PARTIAL": "Cargadas {} / {}",
        "HIGH_RES_GENERATED": "Miniaturas de alta resolución xeradas.",
        "SCANNING_DIRS": "Escaneando directorios...",
        "SELECT_IMAGE_TITLE": "Seleccionar Imaxe",
        "VIEWER_TITLE_PAUSED": " [Pausado]",
        "IMAGE_NOT_IN_VIEW": "A imaxe '{}' non está na vista actual.",
        "VIEWER_TITLE_SLIDESHOW": " [Presentación]",
        "RENAME_VIEWER_TITLE": "Renomear Arquivo",
        "RENAME_VIEWER_TEXT": "Novo nome para '{}':",
        "RENAME_VIEWER_ERROR_EXISTS": "O ficheiro '{}' xa existe.",
        "RENAME_VIEWER_ERROR_SYSTEM": "Erro do Sistema",
        "RENAME_VIEWER_ERROR_TEXT": "Non se puido renomear o ficheiro: {}",
        "ADD_FACE_TITLE": "Engadir Rostro",
        "ADD_PET_TITLE": "Engadir Mascota",
        "ADD_BODY_TITLE": "Engadir Corpo",
        "ADD_OBJECT_TITLE": "Engadir Obxecto",
        "ADD_LANDMARK_TITLE": "Engadir Lugar",
        "ADD_FACE_LABEL": "Nome:",
        "ADD_PET_LABEL": "Nome:",
        "ADD_BODY_LABEL": "Nome:",
        "ADD_OBJECT_LABEL": "Nome:",
        "ADD_LANDMARK_LABEL": "Nome:",
        "NEXT_AREA": "Próxima rexión: {}",
        "DELETE_AREA_TITLE": "Eliminar rexión",
        "REMOVE_PERSON_RECOGNITION_DATA":
        "Eliminar datos de recoñecemento de persoas",
        "PERSON_RECOGNITION_TITLE": "Recoñecemento de persoas",
        "PERSON_RECOGNITION_DATA_REMOVED":
        "Elimináronse os datos de recoñecemento de persoas.",
        "PERSON_RECOGNITION_DATA_NOT_FOUND":
        "Non se atoparon datos de recoñecemento de persoas para esta rexión.",
        "CREATE_TAG_TITLE": "Crear Etiqueta",
        "CREATE_TAG_TEXT": "A etiqueta para '{}' non existe. Desexas crear unha nova?",
        "NEW_PERSON_TAG_TITLE": "Nova Etiqueta de Persoa",
        "NEW_PERSON_TAG_TEXT": "Introduce a ruta completa da etiqueta:",
        "NEW_PET_TAG_TITLE": "Nova Etiqueta de Mascota",
        "NEW_PET_TAG_TEXT": "Introduce a ruta completa da etiqueta:",
        "NEW_BODY_TAG_TITLE": "Nova Etiqueta de Corpo",
        "NEW_BODY_TAG_TEXT": "Introduce a ruta completa da etiqueta:",
        "NEW_OBJECT_TAG_TITLE": "Nova Etiqueta de Obxecto",
        "NEW_OBJECT_TAG_TEXT": "Introduce a ruta completa da etiqueta:",
        "NEW_LANDMARK_TAG_TITLE": "Nova Etiqueta de Lugar",
        "NEW_LANDMARK_TAG_TEXT": "Introduce a ruta completa da etiqueta:",
        "SELECT_TAG_TITLE": "Seleccionar Etiqueta",
        "SELECT_TAG_TEXT": "Atopáronse varias etiquetas para '{}'. Por favor, "
        "selecciona a correcta:",
        "FACE_NAME_TOOLTIP": "Escribe un nome ou selecciónao do historial.",
        "CLEAR_TEXT_TOOLTIP": "Limpar o campo de texto",
        "RENAME_REGION": "Renomear",
        "RENAME_REGION_TITLE": "Renomear rexión",
        "RENAME_REGION_TOOLTIP": "Edit region name",
        "RENAME_LAYOUT": "Renomear diseño",
        "RENAME_LAYOUT_TOOLTIP": "Edit layout name",
        "SHOW_FACES": "Amosar Rostros e outras rexións",
        "DETECT_FACES": "Detectar Rostros",
        "DETECT_PETS": "Detectar Mascotas",
        "DETECT_BODIES": "Detectar Corpos",
        "NO_FACE_LIBS": "Non se atoparon librarías de detección de rostros. Instale "
        "'mediapipe' ou 'face_recognition'.",
        "THUMBNAIL_NO_NAME": "Sen nome",
        "THUMBNAIL_NO_TAGS": "Sen etiquetas",
        "MENU_ABOUT": "Acerca de",
        "MENU_ABOUT_TITLE": "Acerca de {}",
        "MENU_ABOUT_TEXT": "<b>{0}</b> v{1}<br><br>Un visor e xestor de imaxes non "
        "demasiado sinxelo para KDE con soporte para Baloo.<br><br>Feito con vibe coding "
        "por Ignacio Serantes (a IA encargouse de teclear), pero sobre todo grazas ao "
        "traballo da boa xente de KDE e Qt.",
        "MENU_CACHE": "Caché",
        "MENU_CACHE_MAINTENANCE": "Mantemento de caché",
        "MENU_CLEAR_CACHE": "Limpar caché ({} elementos, {:.1f} MB, {:.1f} MB en "
        "disco)",
        "MENU_CLEAN_METADATA_CACHE": "Limpar caché de metadatos obsoletos",
        "MENU_CLEAN_DIRECTORY_CACHE": "Limpar caché de directorios obsoletos",
        "MENU_CLEAN_CACHE": "Limpar entradas de caché inválidas",
        "MENU_SHOW_TAGS": "Amosar Etiquetas",
        "MENU_SHOW_INFO": "Amosar Información",
        "MENU_SHOW_BOOKMARKS": "Amosar marcadores",
        "METADATA_TAB": "Metadatos",
        "BROWSE_TAB": "Explorar",
        "BOOKMARKS_TAB": "Marcadores",
        "BOOKMARKS_SEARCH_PLACEHOLDER": "Buscar marcadores...",
        "BOOKMARKS_TABLE_HEADER": ["Comentario", "Consulta", "Atallo", "Grupo", "Orde"],
        "ADD_BOOKMARK": "Engadir Marcador",
        "OVERWRITE_BOOKMARK": "Sobrescribir Marcador",
        "LOAD_BOOKMARK": "Cargar Marcador",
        "LOAD_BOOKMARK_TOOLTIP": "Cargar marcador",
        "EDIT_BOOKMARK": "Editar Marcador",
        "BOOKMARK_SHORTCUTS_KEY": "Atajo de Marcador",
        "BOOKMARK_SHORTCUTS_KEY_TOOLTIP": "Asignar un atallo ao marcador",
        "DELETE_BOOKMARK": "Borrar Marcador",
        "DELETE_BOOKMARK_TOOLTIP": "Borrar marcador",
        "MOVE_BOOKMARK_UP": "Mover Marcador Arriba",
        "MOVE_BOOKMARK_DOWN": "Mover Marcador Abaixo",
        "MOVE_BOOKMARK_UP_TOOLTIP": "Mover marcador arriba",
        "MOVE_BOOKMARK_DOWN_TOOLTIP": "Mover marcador abaixo",
        "ADD_BOOKMARK_TOOLTIP": "Engadir procura actual a marcadores",
        "OVERWRITE_BOOKMARK_TOOLTIP": "Sobrescribir marcador coa procura actual",
        "EDIT_BOOKMARK_TOOLTIP": "Editar comentario, procura, grupo e orde do marcador",
        "EDIT_BOOKMARK_TITLE": "Editar marcador",
        "BOOKMARK_COMMENT_LABEL": "Comentario:",
        "BOOKMARK_QUERY_LABEL": "Consulta:",
        "BOOKMARK_GROUP_LABEL": "Grupo:",
        "BOOKMARK_SORT_LABEL": "Orde:",
        "BOOKMARK_UNCHANGED": "(Manter actual)",
        "EDIT_COMMENT_TITLE": "Editar Comentario",
        "EDIT_COMMENT_TEXT": "Comentario para '{}':",
        "EDIT_SHORTCUT_TITLE": "Asignar Atallo",
        "EDIT_SHORTCUT_TEXT": "Preme as teclas para '{}':",
        "MOVE_UP": "Subir",
        "MOVE_DOWN": "Baixar",
        "MENU_SHOW_FILTER": "Amosar Filtro",
        "MENU_SHOW_LAYOUTS": "Amosar Deseños",
        "MENU_SHOW_HISTORY": "Amosar Historial",
        "MENU_SHOW_MAPS": "Amosar mapas",
        "MENU_SETTINGS": "Opcións",
        "SETTINGS_GROUP_DUPLICATES": "Duplicados",
        "MENU_DUPLICATES": "Duplicados",
        "MENU_DETECT_CURRENT_SEARCH": "Detectar na procura actual",
        "MENU_DETECT_ALL": "Detectar en todos os arquivos",
        "MENU_FORCE_FULL_ALL_ANALYSIS": "Detectar en todos os arquivos ignorando a caché",
        "MENU_FORCE_FULL_ANALYSIS": "Detectar na procura actual ignorando a caché",
        "MENU_REVIEW_IGNORED": "Revisar ignorados",
        "MENU_HASHES_MAINTENANCE": "Manteñemento de hashes",
        "MENU_CLEAN_UP_HASHES": "Limpar",
        "MENU_REPAIR_DATABASE": "Reparar índice",
        "MENU_CLEAR_EXCEPTIONS": "Borrar todas asparellas ignoradas",
        "CONFIRM_CLEAR_EXCEPTIONS_TITLE": "Confirmar borrado de parellas ignoradas",
        "CONFIRM_CLEAR_EXCEPTIONS_TEXT": "Seguro que queres borrar todas as parellas "
        "de duplicados ignoradas? Volveranse detectar no vindeiro escaneo.",
        "REPAIRING_DATABASE": "Reparando índice de duplicados...",
        "MENU_CLEAR_HASHES": "Limpar hashes ({} elementos, {:.1f} MB en disco)",
        "CONFIRM_CLEAR_HASHES_TITLE": "Confirmar Limpeza de Hashes",
        "CONFIRM_CLEAR_HASHES_TEXT": "Seguro que queres eliminar permanentemente toda "
        "a base de datos de hashes?",
        "CONFIRM_CLEAR_HASHES_INFO": "Isto eliminará todos os hashes de imaxes "
        "calculados. Rexeneraranse a medida que detectes duplicados, o que pode ser "
        "lento. Esta acción non se pode deshacer.",
        "SETTINGS_DUPLICATE_METHOD_LABEL": "Método:",
        "SETTINGS_DUPLICATE_METHOD_TOOLTIP": "Selecciona o método para a detección "
        "de duplicados.",
        "METHOD_HISTOGRAM_HASHING": "Histograma + Hashing",
        "METHOD_RESNET": "ResNet (Baseado en IA)",
        "SETTINGS_DUPLICATE_TRANSITIVE_IGNORE_LABEL": "Deducir parellas ignoradas",
        "SETTINGS_DUPLICATE_TRANSITIVE_IGNORE_TOOLTIP": "Se se manteñen A-B e B-C, ignora "
        "tamén A-C agás que sexa máis parecida ca elas ou un duplicado exacto.",
        "SETTINGS_DUPLICATE_CONFIRM_DELETE_LABEL": "Confirmar antes de borrar "
        "duplicados",
        "SETTINGS_DUPLICATE_WHITELIST_LABEL": "Lista branca (cartafoles a incluír):",
        "SETTINGS_DUPLICATE_WHITELIST_TOOLTIP": "Rutas de cartafoles separadas por "
        "comas para escanear ao usar 'Detectar todos'.",
        "SETTINGS_DUPLICATE_BLACKLIST_LABEL": "Lista negra (cartafoles a excluír):",
        "SETTINGS_DUPLICATE_BLACKLIST_TOOLTIP": "Rutas de cartafoles separadas por "
        "comas para ignorar durante escaneos de 'Detectar todos'.",
        "SETTINGS_DUPLICATE_SCAN_COUNT_LABEL": "Imaxes atopadas para 'Detectar "
        "todos': {}",
        "SETTINGS_DEFAULT_DELETE_TO_TRASH_LABEL": "A tecla Supr envía á papeleira por "
        "defecto",
        "SETTINGS_DEFAULT_DELETE_TO_TRASH_TOOLTIP": "Se está marcada, ao premer a "
        "tecla Supr moveranse os ficheiros á papeleira. Se non, eliminaranse "
        "permanentemente.",
        "SETTINGS_DUPLICATE_CONFIRM_DELETE_TOOLTIP": "Amosa un diálogo de confirmación "
        "antes de mover unha imaxe duplicada á papeleira.",
        "SETTINGS_DUPLICATE_THRESHOLD_LABEL": "Umbral de similitude de duplicados:",
        "SETTINGS_DUPLICATE_THRESHOLD_TOOLTIP": "Establece o umbral de similitude "
        "(50-100%). Valores máis altos significan que as imaxes deben ser máis "
        "parecidas para considerarse duplicadas.",
        "CONFIRM_DUPLICATE_THRESHOLD_TITLE": "Confirmar cambio do umbral de similitude",
        "CONFIRM_DUPLICATE_THRESHOLD_TEXT": "Ao cambiar o valor do umbral de similitude "
        "de duplicados borraranse as cachés de busca existentes ao gardar a configuración.\n\nDesexa continuar?",
        "SETTINGS_SIMILAR_THRESHOLD_LABEL": "Umbral de similitude de imaxes similares:",
        "SETTINGS_SIMILAR_THRESHOLD_TOOLTIP": "Establece o umbral de similitude "
        "para imaxes similares (40-100%). Valores máis altos significan que as "
        "imaxes deben ser máis parecidas para considerarse similares.",
        "SETTINGS_DUPLICATE_AI_ENABLED_LABEL": "Usar similitude por IA (FAISS/MediaPipe) "
        "para a detección de duplicados",
        "SETTINGS_DUPLICATE_AI_THRESHOLD_LABEL": "Umbral de similitude IA:",
        "SETTINGS_DUPLICATE_AI_THRESHOLD_TOOLTIP": "Establece o umbral de similitude IA "
        "(70-100%) usado pola detección de duplicados. Valores máis altos reportan "
        "menos imaxes similares e máis seguras. É independente do umbral de hash.",
        "SETTINGS_DUPLICATE_AI_MISSING_LIBS": "As librarías 'faiss' e 'mediapipe' son "
        "necesarias para a detección de similitude por IA pero non se atoparon. "
        "Esta función está deshabilitada.",
        "SETTINGS_DUPLICATE_MISSING_LIBS": "A librería 'imagehash' é necesaria para a "
        "detección de duplicados pero non se atopou. Esta función está desactivada.",
        "MENU_DETECT_DUPLICATES": "Detectar Duplicados",
        "DUPLICATE_WHITELIST_EMPTY": "A lista branca está baleira. Por favor, "
        "configúrea en Opcións.",
        "DUPLICATE_DETECTION_TITLE": "Detección de Duplicados",
        "DUPLICATE_ALREADY_RUNNING": "A detección de duplicados xa está en curso.",
        "DUPLICATE_NO_IMAGES": "Non hai imaxes cargadas para detectar duplicados.",
        "DUPLICATE_STARTING": "Iniciando detección de duplicados...",
        "DUPLICATE_PROGRESS": "Detección de duplicados: {message} ({current}/{total})",
        "DUPLICATE_NONE_FOUND": "Non se atoparon duplicados.",
        "DUPLICATE_FOUND_TITLE": "Duplicados Atopados",
        "DUPLICATE_FOUND_MSG": "Atopáronse os seguintes duplicados:\n",
        "DUPLICATE_FOUND_MORE": "... e {count} máis.",
        "DUPLICATE_FINISHED": "Detección de duplicados finalizada.",
        "DUPLICATE_MSG_HASHING": "Procesando {filename}",
        "DUPLICATE_MSG_CHECKING": "Comprobando {filename}",
        "DUPLICATE_MSG_ANALYZING": "Analizando {filename}",
        "DUPLICATE_MSG_LOADING_PENDING": "Cargando duplicados pendentes: {filename}",
        "DUPLICATE_CACHE_ERROR": "Erro na caché de duplicados: {error}",
        "DUPLICATE_IGNORE_ERROR": "Non se puido gardar a parella ignorada. Comproba que ambos ficheiros sexan accesibles.",
        "DUPLICATE_MANAGER_TITLE": "Xestionar Imaxes Duplicadas",
        "DUPLICATE_DELETE_LEFT": "Papeleira Esquerda",
        "DUPLICATE_DELETE_RIGHT": "Papeleira Dereita",
        "CONFIRM_TRASH_TITLE": "Mover á papeleira",
        "CONFIRM_TRASH_TEXT": "Desexas mover esta imaxe á papeleira?",
        "DUPLICATE_KEEP_BOTH": "Manter Ambas (Ignorar)",
        "DUPLICATE_KEEP_BOTH_TOOLTIP": "Manter Ambas (Ignorar). Ctrl+clic: ignora todas "
        "as parellas da lista. Maiús+clic: desfai o último ignorar",
        "DUPLICATE_KEEP_GROUP": "Manter Grupo",
        "DUPLICATE_KEEP_GROUP_TOOLTIP": "Mantén todas as imaxes do grupo actual (ignora "
        "todas as súas parellas). Maiús+clic en Manter Ambas desfaino",
        "DUPLICATE_COL_GROUP": "Grupo",
        "DUPLICATE_GROUP_TOOLTIP": "Grupo {group}: {files} imaxes, {pairs} parellas",
        "DUPLICATE_INFERRED_IGNORES": "{count} parellas máis ignoradas por dedución",
        "DUPLICATE_UNDO_IGNORE_NOTHING": "Non hai ningunha acción de ignorar que desfacer.",
        "DUPLICATE_UNDO_IGNORE_MISSING": "Algunhas parellas non se puideron restaurar porque "
        "un dos seus ficheiros xa non existe.",
        "DUPLICATE_SKIP": "Omitir",
        "DUPLICATE_REMOVE_IGNORED": "Eliminar de ignorados",
        "DUPLICATE_INFO_FORMAT": "{size} - {width}x{height}",
        "DUPLICATE_TAB_SIDE_BY_SIDE": "Lado a lado",
        "DUPLICATE_TAB_OVERLAY": "Superposición",
        "DUPLICATE_OVERLAY_TOGGLE": "Alternar",
        "DUPLICATE_OVERLAY_SPLIT": "Cortinilla",
        "DUPLICATE_OVERLAY_DIFFERENCE": "Diferencia",
        "DUPLICATE_OVERLAY_OPACITY": "Opacidade",
        "DUPLICATE_OVERLAY_OPACITY_LABEL": "Opacidade da capa superior: {value}%",
        "DUPLICATE_OVERLAY_RESET": "Restablecer vista / aliñamento",
        "DUPLICATE_OVERLAY_RESET_TOOLTIP": "Restablece o zoom e a posición da capa superior",
        "DUPLICATE_OVERLAY_RESET_SPLIT_TOOLTIP": "Restablece zoom/posición e centra o divisor",
        "DUPLICATE_OVERLAY_RESET_OPACITY_TOOLTIP": "Restablece zoom/posición e pon a opacidade ao 50 %",
        "DUPLICATE_OVERLAY_SWAP": "Intercambiar capas",
        "DUPLICATE_OVERLAY_SWAP_TOOLTIP": "Intercambia cal imaxe actúa como capa superior e inferior",
        "DUPLICATE_OVERLAY_MOUSE_HINT": "Roda/arrastrar: ambas capas · Shift: só a superior · "
        "Ctrl: só a inferior · Dobre clic: axustar / 1:1",
        "DUPLICATE_OVERWRITE": "Sobrescribir",
        "DUPLICATE_OVERWRITE_TOOLTIP": "Renomea a imaxe seleccionada co nome da outra, "
        "substituíndoa",
        "DUPLICATE_OVERWRITE_CONFIRM_TITLE": "Confirmar sobrescritura",
        "DUPLICATE_OVERWRITE_CONFIRM_TEXT": "A imaxe:\n{source}\nrenomearase como:\n"
        "{target}\nsubstituíndo o ficheiro existente, que se moverá antes á papeleira.\n\n"
        "¿Continuar?",
        "DUPLICATE_OVERWRITE_CONFIRM_EXT_NOTE": "Nota: as extensións difiren. O ficheiro final "
        "será:\n{final}",
        "DUPLICATE_OVERWRITE_NO_SELECTION": "Ambas imaxes deben existir para sobrescribir.",
        "DUPLICATE_OVERWRITE_ERROR": "Non se puido sobrescribir a imaxe: {error}",
        "DUPLICATE_OVERLAY_TOP_LEGEND": "Superior: {name}",
        "DUPLICATE_OVERLAY_BOTTOM_LEGEND": "Inferior: {name}",
        "DUPLICATE_OVERLAY_FIT_1_1": "Axustar 1:1",
        "DUPLICATE_LINK_PANES_TOOLTIP": "Sincroniza zoom e desprazamento (só Lado a lado)",
        "DUPLICATE_SIZE_LABEL": "Tamaño: {size}",
        "DUPLICATE_RESOLUTION_LABEL": "Resolución: {width}x{height}",
        "VIEWER_MENU_LINK_PANES": "Vincular Paneis",
        "DUPLICATE_OPEN_COMPARISON": "Abrir Comparación",
        "DUPLICATE_LIST_HEADER": "Parellas Duplicadas",
        "DUPLICATE_COL_TYPE": "Tipo",
        "DUPLICATE_COL_HASH": "% Hash",
        "DUPLICATE_COL_AI": "% IA",
        "DUPLICATE_TYPE_BOTH": "Ambos",
        "DUPLICATE_TYPE_HASH": "Duplicado",
        "DUPLICATE_TYPE_AI": "Similar",
        "DUPLICATE_TYPE_MISSING": "—",
        "DUPLICATE_FILTER_ALL": "Amosar todos",
        "DUPLICATE_FILTER_DUPLICATES": "Só duplicados",
        "DUPLICATE_FILTER_SIMILAR": "Só similares",
        "DUPLICATE_FILTER_BOTH": "Confirmados por ambos",
        "DUPLICATE_MSG_AI_EMBEDDING": "Xerando vectores IA {current}/{total}",
        "DUPLICATE_MSG_AI_SEARCH": "Buscando imaxes similares...",
        "DUPLICATE_AI_OVERWRITE_DISABLED_TOOLTIP": "Sobrescribir só está dispoñible "
        "para duplicados (hai % de hash). As imaxes similares poden diferir.",
        "IGNORED_DATE": "Data Ignorado",
        "SETTINGS_GROUP_SCANNER": "Escáner",
        "SETTINGS_GROUP_AREAS": "Rexións",
        "SETTINGS_GROUP_THUMBNAILS": "Miniaturas",
        "SETTINGS_GROUP_VIEWER": "Visor de Imaxes",
        "SETTINGS_GROUP_TAGS": "Etiquetas",
        "SETTINGS_VISIBLE_TAGS_TAB": "Etiquetas visibles",
        "SETTINGS_VISIBLE_TAGS_DESCRIPTION": "Usa unha expresión regular por liña. "
        "Se hai lista branca, só se inclúen as coincidencias; as coincidencias da "
        "lista negra sempre se exclúen. Compárase a ruta xerárquica completa. Se se "
        "agocha unha etiqueta pai, tamén se agochan as súas descendentes. Etiquetas "
        "usadas nunca se filtran.",
        "SETTINGS_VISIBLE_TAGS_WHITELIST_LABEL": "Lista branca (incluír coincidencias):",
        "SETTINGS_VISIBLE_TAGS_BLACKLIST_LABEL": "Lista negra (excluír coincidencias):",
        "SETTINGS_VISIBLE_TAGS_WHITELIST_TOOLTIP": "Déixaa baleira para incluír todas "
        "as etiquetas. Introduce unha expresión regular por liña.",
        "SETTINGS_VISIBLE_TAGS_BLACKLIST_TOOLTIP": "Déixaa baleira para non excluír "
        "ningunha etiqueta. Introduce unha expresión regular por liña.",
        "SETTINGS_VISIBLE_TAGS_INVALID_TITLE": "Expresión regular non válida",
        "SETTINGS_VISIBLE_TAGS_INVALID_TEXT": "Expresión regular non válida '{}':\n{}",
        "SETTINGS_PERSON_TAGS_LABEL": "Etiquetas de persoa:",
        "SETTINGS_FACE_ENGINE_LABEL": "Motor de detección de caras:",
        "SETTINGS_FACE_COLOR_LABEL": "Cor do cadro de cara:",
        "SETTINGS_MRU_TAGS_COUNT_LABEL": "Máximo número de etiquetas recentes:",
        "SETTINGS_PET_TAGS_LABEL": "Etiquetas de mascota:",
        "SETTINGS_PET_ENGINE_LABEL": "Motor de detección de mascotas:",
        "SETTINGS_PET_COLOR_LABEL": "Cor do cadro de mascota:",
        "SETTINGS_PET_HISTORY_COUNT_LABEL": "Máximo historial de mascotas:",
        "SETTINGS_PET_TAGS_TOOLTIP": "Etiquetas raíz para mascotas, "
        "separadas por comas. Só etiquetas de primeiro nivel, sen '/'.",
        "SETTINGS_PET_ENGINE_TOOLTIP": "Libraría utilizada para a detección de "
        "mascotas.",
        "SETTINGS_PET_COLOR_TOOLTIP": "Cor do cadro delimitador debuxado arredor "
        "das mascotas detectadas.",
        "SETTINGS_PET_HISTORY_TOOLTIP": "Número máximo de nomes de mascotas usados "
        "recentemente para lembrar.",
        "TYPE_FACE": "Cara",
        "TYPE_PET": "Mascota",
        "TYPE_BODY": "Corpo",
        "TYPE_OBJECT": "Obxecto",
        "TYPE_LANDMARK": "Lugar",
        "SETTINGS_BODY_TAGS_LABEL": "Etiquetas de corpo:",
        "SETTINGS_BODY_ENGINE_LABEL": "Motor de detección de corpos:",
        "SETTINGS_BODY_COLOR_LABEL": "Cor do cadro de corpo:",
        "SETTINGS_BODY_HISTORY_COUNT_LABEL": "Máximo historial de corpos:",
        "SETTINGS_BODY_TAGS_TOOLTIP": "Etiquetas raíz para corpos, "
        "separadas por comas. Só etiquetas de primeiro nivel, sen '/'.",
        "SETTINGS_BODY_ENGINE_TOOLTIP": "Libraría utilizada para a detección de "
        "corpos.",
        "SETTINGS_BODY_COLOR_TOOLTIP": "Cor do cadro delimitador debuxado arredor "
        "dos corpos detectados.",
        "SETTINGS_BODY_HISTORY_TOOLTIP": "Número máximo de nomes de corpos usados "
        "recentemente para lembrar.",
        "SETTINGS_OBJECT_TAGS_LABEL": "Etiquetas de obxecto:",
        "SETTINGS_OBJECT_ENGINE_LABEL": "Motor de detección de obxectos:",
        "SETTINGS_OBJECT_COLOR_LABEL": "Cor do cadro de obxecto:",
        "SETTINGS_OBJECT_HISTORY_COUNT_LABEL": "Máximo historial de obxectos:",
        "SETTINGS_OBJECT_TAGS_TOOLTIP": "Etiquetas raíz para obxectos, "
        "separadas por comas. Só etiquetas de primeiro nivel, sen '/'.",
        "SETTINGS_OBJECT_ENGINE_TOOLTIP": "Libraría utilizada para a detección de "
        "obxectos.",
        "SETTINGS_OBJECT_COLOR_TOOLTIP": "Cor do cadro delimitador debuxado arredor "
        "dos obxectos.",
        "SETTINGS_OBJECT_HISTORY_TOOLTIP": "Número máximo de nomes de obxectos "
        "usados recentemente para lembrar.",
        "SETTINGS_LANDMARK_TAGS_LABEL": "Etiquetas de lugar:",
        "SETTINGS_LANDMARK_ENGINE_LABEL": "Motor de detección de lugares:",
        "SETTINGS_LANDMARK_COLOR_LABEL": "Cor do cadro de lugar:",
        "SETTINGS_LANDMARK_HISTORY_COUNT_LABEL": "Máximo historial de lugares:",
        "SETTINGS_LANDMARK_TAGS_TOOLTIP": "Etiquetas raíz para lugares/monumentos, "
        "separadas por comas. Só etiquetas de primeiro nivel, sen '/'.",
        "SETTINGS_LANDMARK_ENGINE_TOOLTIP": "Libraría utilizada para a detección "
        "de lugares.",
        "SETTINGS_LANDMARK_COLOR_TOOLTIP": "Cor do cadro delimitador debuxado "
        "arredor dos lugares.",
        "SETTINGS_LANDMARK_HISTORY_TOOLTIP": "Número máximo de nomes de lugares "
        "usados recentemente para lembrar.",
        "SETTINGS_PATH_NOT_FOUND_WARNING": "Advertencia: A ruta non existe ou "
        "non é un directorio: {}",
        "SETTINGS_USE_LAST_NAME_LABEL": "Usar o último nome por defecto",
        "SETTINGS_USE_LAST_NAME_TOOLTIP": "Rechea automáticamente a ventá de "
        "asignación có último nome utilizado.",
        "SETTINGS_PERSON_RECOGNITION_ENABLE_LABEL": "Activar recoñecemento de persoas",
        "SETTINGS_UNRECOGNIZED_PERSON_TAG_LABEL": "Etiqueta de persoa non recoñecida:",
        "SETTINGS_UNRECOGNIZED_PERSON_ACTION_LABEL": "Acción persoa non recoñecida:",
        "SETTINGS_UNRECOGNIZED_ACTION_ASK": "Preguntar",
        "SETTINGS_UNRECOGNIZED_ACTION_ASSIGN": "Asignar etiqueta de persoa non recoñecida",

        "SETTINGS_FACE_HISTORY_COUNT_LABEL": "Máximo historial de caras:",
        "SETTINGS_THUMBS_REFRESH_LABEL": "Intervalo refresco miniaturas (ms):",
        "SETTINGS_THUMBS_BG_COLOR_LABEL": "Cor de fondo de miniaturas:",
        "SETTINGS_THUMBS_FILENAME_COLOR_LABEL": "Cor do nome de ficheiro:",
        "SETTINGS_THUMBS_TAGS_COLOR_LABEL": "Cor das etiquetas das miniaturas:",
        "SETTINGS_THUMBS_RATING_COLOR_LABEL": "Cor da valoración das miniaturas:",
        "SETTINGS_THUMBS_FILENAME_FONT_SIZE_LABEL": "Tamaño da fonte do nome de "
        "ficheiro:",
        "SETTINGS_SCAN_THREADS_LABEL": "Fios de xeración:",
        "SETTINGS_SCAN_THREADS_TOOLTIP": "Número máximo de fios simultaneos para "
        "xerar miniaturas.",
        "SETTINGS_THUMBS_TAGS_FONT_SIZE_LABEL": "Tamaño da fonte das etiquetas:",
        "SETTINGS_SCAN_MAX_LEVEL_LABEL": "Nivel Máximo de Escaneo:",
        "SETTINGS_SCAN_BATCH_SIZE_LABEL": "Tamaño do Lote de Escaneo:",
        "SETTINGS_SCANNER_SEARCH_ENGINE_LABEL": "Motor de busca de ficheiros:",
        "SETTINGS_SCANNER_SEARCH_ENGINE_TOOLTIP": "Motor a usar para buscar ficheiros. "
        "'Bagheera' usa a libraría de BagheeraSearch. 'Baloo' usa o comando de "
        "'baloosearch'.",
        "SETTINGS_SCAN_MAX_LEVEL_TOOLTIP": "Profundidade máxima de directorio para "
        "escanear recursivamente.",
        "SETTINGS_SCAN_BATCH_SIZE_TOOLTIP": "Número de imaxes a cargar en cada lote.",
        "SETTINGS_SCAN_HIDDEN_DIRS_LABEL": "Escanear directorios ocultos",
        "SETTINGS_SCAN_HIDDEN_DIRS_TOOLTIP": "Se está activado, os directorios cuxo "
        "nome comeza con '.' serán explorados e mostrados durante o escaneo.",
        "SETTINGS_SCAN_HIDDEN_FILES_LABEL": "Escanear ficheiros ocultos",
        "SETTINGS_SCAN_HIDDEN_FILES_TOOLTIP": "Se está activado, os ficheiros cuxo "
        "nome comeza con '.' serán incluídos nos resultados do escaneo.",
        "SETTINGS_PERSON_TAGS_TOOLTIP": "Etiquetas raíz para persoas, "
        "separadas por comas. Só etiquetas de primeiro nivel, sen '/'.",
        "SETTINGS_FACE_ENGINE_TOOLTIP": "Libraría utilizada para a detección de "
        "rostros (recoméndase MediaPipe).",
        "SETTINGS_FACE_COLOR_TOOLTIP": "Cor do cadro delimitador debuxado arredor dos "
        "rostros detectados.",
        "SETTINGS_MRU_TAGS_TOOLTIP": "Número máximo de etiquetas usadas recentemente "
        "para lembrar.",
        "SETTINGS_FACE_HISTORY_TOOLTIP": "Número máximo de nomes de rostros usados "
        "recentemente para lembrar.",
        "SETTINGS_THUMBS_REFRESH_TOOLTIP": "Atraso en milisegundos antes de actualizar "
        "as miniaturas tras redimensionar.",
        "SETTINGS_THUMBS_BG_COLOR_TOOLTIP": "Cor de fondo da vista de grade de "
        "miniaturas.",
        "SETTINGS_THUMBS_FILENAME_COLOR_TOOLTIP": "Cor de fonte para nomes de ficheiro "
        "en miniaturas.",
        "SETTINGS_THUMBS_TAGS_COLOR_TOOLTIP": "Cor de fonte para etiquetas en "
        "miniaturas.",
        "SETTINGS_THUMBS_RATING_COLOR_TOOLTIP": "Cor para as estrelas de valoración en "
        "miniaturas.",
        "SETTINGS_THUMBS_FILENAME_FONT_SIZE_TOOLTIP": "Tamaño de fonte para nomes de "
        "ficheiro en miniaturas.",
        "SETTINGS_THUMBS_TAGS_FONT_SIZE_TOOLTIP": "Tamaño de fonte para etiquetas en "
        "miniaturas.",
        "SEARCH_ENGINE_NATIVE": "Bagheera",
        "SEARCH_ENGINE_BALOO": "Baloo",
        "SETTINGS_THUMBS_FILENAME_LINES_LABEL": "Liñas para nome de ficheiro:",
        "SETTINGS_THUMBS_FILENAME_LINES_TOOLTIP": "Número de liñas para o nome do "
        "ficheiro debaixo da miniatura.",
        "SETTINGS_THUMBS_FOLDER_NAME_LINES_LABEL": "Liñas para nome de cartafol:",
        "SETTINGS_THUMBS_FOLDER_NAME_LINES_TOOLTIP": "Número de liñas para o "
        "nome do cartafol debaixo das miniaturas de cartafol.",
        "SETTINGS_THUMBS_TAGS_LINES_LABEL": "Liñas para etiquetas:",
        "SETTINGS_THUMBS_TOOLTIP_BG_COLOR_LABEL": "Cor de fondo do tooltip:",
        "SETTINGS_THUMBS_TOOLTIP_FG_COLOR_LABEL": "Cor do texto do tooltip:",
        "SETTINGS_THUMBS_TOOLTIP_FG_COLOR_TOOLTIP": "Cor do texto para os tooltips "
        "nas miniaturas.",
        "SETTINGS_THUMBS_TOOLTIP_BG_COLOR_TOOLTIP": "Cor de fondo para os tooltips "
        "nas miniaturas.",
        "SETTINGS_THUMBS_TAGS_LINES_TOOLTIP": "Número de liñas para o texto das "
        "etiquetas debaixo da miniatura.",
        "SETTINGS_THUMBS_SHOW_FILENAME_LABEL": "Amosar nome de ficheiro",
        "SETTINGS_THUMBS_SHOW_RATING_LABEL": "Amosar valoración",
        "SETTINGS_THUMBS_SHOW_TAGS_LABEL": "Amosar etiquetas",
        "SETTINGS_THUMBS_SHOW_TIMELINE_LABEL": "Amosar liña de tempo dos grupos",
        "SETTINGS_THUMBS_SHOW_TIMELINE_TOOLTIP": "Amosar ou ocultar a liña de tempo "
        "dos grupos de miniaturas.",
        "SETTINGS_THUMBS_SHOW_FILENAME_TOOLTIP": "Amosar ou ocultar o nome do ficheiro "
        "debaixo da miniatura.",
        "SETTINGS_THUMBS_SHOW_RATING_TOOLTIP": "Amosar ou ocultar as estrelas de "
        "valoración debaixo da miniatura.",
        "SETTINGS_THUMBS_SHOW_TAGS_TOOLTIP": "Amosar ou ocultar as etiquetas debaixo "
        "da miniatura.",
        "SETTINGS_VIEWER_WHEEL_SPEED_LABEL": "Velocidade da roda do rato no visor:",
        "SETTINGS_VIEWER_AUTO_RESIZE_LABEL": "Redimensionar xanela automaticamente",
        "SETTINGS_VIEWER_AUTO_RESIZE_TOOLTIP": "Redimensiona a xanela automaticamente "
        "ao facer zoom ou cambiar de imaxe para axustarse ao contido.",
        "SETTINGS_VIEWER_WHEEL_SPEED_TOOLTIP": "Axusta a velocidade coa que a roda do "
        "rato cambia de imaxe no visor.",
        "SETTINGS_DOWNLOAD_MEDIAPIPE_MODEL": "Descargar Modelo",
        "SETTINGS_DOWNLOAD_MEDIAPIPE_MODEL_TOOLTIP": "Descarga o ficheiro de modelo "
        "necesario para a detección de caras con MediaPipe.",
        "MEDIAPIPE_DOWNLOADING_TITLE": "Descargando Modelo",
        "MEDIAPIPE_DOWNLOADING_TEXT": "Descargando o modelo de detección de caras de "
        "MediaPipe...",
        "MEDIAPIPE_DOWNLOAD_SUCCESS_TITLE": "Descarga Completa",
        "MEDIAPIPE_DOWNLOAD_SUCCESS_TEXT": "O modelo de MediaPipe descargouse "
        "correctamente.",
        "MEDIAPIPE_DOWNLOAD_ERROR_TITLE": "Erro de Descarga",
        "MEDIAPIPE_DOWNLOAD_ERROR_TEXT": "Fallo ao descargar o modelo de MediaPipe: {}",
        "MENU_VIEWER_SETTINGS": "Opcións do Visor",
        "MENU_FILMSTRIP_POSITION": "Posición da Tira de Imaxes",
        "VIEWER_MENU_COMPARE": "Modo Comparación",
        "FILMSTRIP_BOTTOM": "Abaixo",
        "FILMSTRIP_LEFT": "Esquerda",
        "FILMSTRIP_TOP": "Arriba",
        "FILMSTRIP_RIGHT": "Dereita",
        "FILMSTRIP_POS_CHANGED_INFO": "A nova posición da tira de imaxes aplicarase "
        "aos novos visores que se abran.",
        "MENU_SHOW_SHORTCUTS": "Configurar Atallos de Teclado...",
        "COMPARE_LINKED": " [Vencellado]",
        "COMPARE_UNLINKED": " [Desvencellado]",
        "CROP_INDICATOR": " [RECORTE]",
        "OPEN_WITH_OTHER": "Abrir con outra aplicación...",
        "COLLAPSE_EXPAND_GROUP": "Contraer/Expandir Grupo",
        "PREVIOUS_GROUP": "Grupo anterior",
        "NEXT_GROUP": "Grupo seguinte",
        "SEARCH_PREVIOUS": "Busca anterior",
        "SEARCH_NEXT": "Busca seguinte",
        "SEARCH_REFRESH": "Actualizar busca actual",
        "MENU_TOGGLE_MAIN_WINDOW": "Amosar/Ocultar xanela principal",
        "LOADING_DATA": "Cargando datos...",
        "SETTINGS_PLACEHOLDER_TAGS": "etiqueta1, etiqueta2, cartafol/etiqueta",
        "SETTINGS_PLACEHOLDER_ROOT_TAGS": "etiqueta1, etiqueta2",
        "THUMBNAILS_GENERATE_PROGRESS": "Xerando miniaturas de {}px: {}/{}",
        "THUMBNAILS_REGENERATE_PROGRESS": "Rexerando miniatura: {}/{}",
        "SAVE_CROP_TITLE": "Gardar Imaxe Recortada",
        "SHORTCUTS_TITLE": "Atallos de Teclado",
        "SHORTCUTS_ACTION": "Acción",
        "SHORTCUTS_KEY": "Atallo",
        "CLOSE": "Pechar",
        "SHORTCUT_EDIT_TITLE": "Cambiar Atallo",
        "SHORTCUT_EDIT_LABEL": "Novo Atallo para '{}'",
        "SHORTCUT_CONFLICT_TITLE": "Conflito de Atallos",
        "SHORTCUT_CONFLICT_TEXT": "O atallo '{}' xa está asignado a '{}'.",
        "SHORTCUT_OVERRIDE_QUESTION": "Desexas sobrescribilo?",
        "SHORTCUT_SEARCH_PLACEHOLDER": "Buscar atallos...",
        "CACHE_CLEANING": "Limpando caché...",
        "CACHE_CLEANED": "Caché limpada. Elimináronse {} entradas inválidas.",
        "CACHE_CLEARED": "Caché de miniaturas limpada.",
        "CONFIRM_CLEAR_CACHE_TITLE": "Confirmar Limpeza de Caché",
        "CONFIRM_CLEAR_CACHE_TEXT": "Seguro que queres eliminar permanentemente toda "
        "a caché de miniaturas?",
        "CONFIRM_CLEAR_CACHE_INFO": "Isto eliminará todas as miniaturas da caché da "
        "memoria e do disco. Rexeneraranse mentres navegas, o que pode ser "
        "lento. Esta acción non se pode desfacer.",
        "CONFIRM_DELETE_TITLE": "Confirmar Borrado Permanente",
        "CONFIRM_DELETE_TEXT": "Desexas eliminar permanentemente esta imaxe?",
        "CONFIRM_DELETE_INFO": "Ficheiro: {}\n\nEsta acción NON se pode desfacer.",
        "SYSTEM_ERROR": "Erro do Sistema",
        "ERROR_DELETING_FILE": "Erro ao intentar borrar o ficheiro:\n{}",
        "RENAME_FILE_TITLE": "Renomear Ficheiro",
        "RENAME_FILE_TEXT": "Novo nome para '{}':",
        "RENAME_EMPTY_NAME": "O nome do ficheiro non pode estar baleiro.",
        "RENAME_ERROR_TITLE": "Erro ao renomear",
        "RENAME_ERROR_EXISTS": "O ficheiro '{}' xa existe.",
        "FILE_RENAMED": "Ficheiro renomeado a {}",
        "ERROR_RENAME": "Non se puido renomear o ficheiro: {}",
        "ERROR_JPEG_METADATA_LIMIT": "Límite de metadatos excedido para '{}'. Este "
        "ficheiro JPEG xa ten demasiados metadatos (XMP) para gardar máis.",
        "MAIN_DOCK_TITLE": "Panel principal",
        "LAYOUTS_TAB": "Deseños",
        "LAYOUTS_TABLE_HEADER": ["Nome", "Última Modificación"],
        "SAVE_LAYOUT_TITLE": "Gardar Deseño",
        "SAVE_LAYOUT_TEXT": "Introduce un nome para o deseño:",
        "LAYOUT_NAME_REQUIRED": "É necesario indicar un nome para o deseño.",
        "LAYOUT_EXISTS_TITLE": "O deseño xa existe",
        "LAYOUT_EXISTS_TEXT": "Desexas sobrescribir o deseño \"{}\"?",
        "LAYOUT_EXISTS_INFO": "Esta acción NON se pode desfacer.",
        "LAYOUT_SAVED": "Deseño '{0}' gardado.",
        "ERROR_SAVING_LAYOUT": "Non se puido gardar o deseño: {}",
        "LOAD_LAYOUT_TITLE": "Cargar Deseño",
        "NO_LAYOUTS_FOUND": "Non se atoparon deseños gardados.",
        "SELECT_LAYOUT": "Seleccionar deseño:",
        "LAYOUT_SORT_BY": "Ordenar por:",
        "LAYOUT_SORT_LAST_USED": "Último uso",
        "LAYOUT_SORT_NAME": "Nome",
        "LAYOUT_SORT_CREATED": "Data de creación",
        "LAYOUT_SORT_ORDER": "Orde:",
        "LAYOUT_SORT_ASCENDING": "Ascendente",
        "LAYOUT_SORT_DESCENDING": "Descendente",
        "LAYOUT_SELECTION_HEADERS": ["Nome", "Último uso", "Creado"],
        "ERROR_RECORDING_LAYOUT_USAGE": "Non se puido actualizar a data de uso do deseño: {}",
        "LAYOUT_RESTORED": "Deseño restaurado.",
        "ERROR_LOADING_LAYOUT_TITLE": "{}: Erro",
        "ERROR_LOADING_LAYOUT_TEXT": "Fallo ao cargar o ficheiro de deseño:\n\"{}\"",
        "RENAME_LAYOUT_TITLE": "Renomear Deseño",
        "RENAME_LAYOUT_TEXT": "Novo Nome:",
        "COPY_LAYOUT_TITLE": "Copiar Deseño",
        "COPY_LAYOUT_TEXT": "Novo Nome:",
        "LAYOUT_ALREADY_EXISTS": "O deseño xa existe.",
        "CONFIRM_DELETE_LAYOUT_TITLE": "Confirmar Eliminación",
        "CONFIRM_DELETE_LAYOUT_TEXT": "Eliminar o deseño '{}'?",
        "INFO_TAB": "Información",
        "INFO_RATING_LABEL": "Puntuación:",
        "INFO_COMMENT_LABEL": "Comentario:",
        "INFO_VALUES_DIFFER": "Os ficheiros seleccionados teñen valores diferentes.",
        "COMMENT_APPLY_CHANGES": "Aplicar Cambios",
        "ENTER_COMMENT": "Escribe un comentario...",
        "TAGS_TAB": "Etiquetas",
        "TAG_FILTER_TAB": "Filtro",
        "TAG_SEARCH_PLACEHOLDER": "Buscar etiquetas...",
        "TAG_APPLY_CHANGES": "Aplicar Cambios",
        "TAG_USED_TAGS": "⭐ ETIQUETAS USADAS",
        "TAG_ALL_TAGS": "📂 TÓDALAS ETIQUETAS",
        "TAG_NEW_TAG_TITLE": "Nova Etiqueta",
        "SEARCH_BY_TAG": "Buscar por esta etiqueta",
        "SEARCH_BY_TAG_ON_NEW_SESSION": "Buscar por esta etiqueta en unha nova sesión",
        "TAG_ADD_TOOLTIP": "Crear unha nova etiqueta",
        "TAG_REFRESH_TOOLTIP": "Refrescar etiquetas dispoñibles dende a base de datos "
        "de Baloo",
        "TAG_NEW_TAG_TEXT": "Introduce o nome da etiqueta (usa / para "
        "xerarquía):",
        "SEARCH_ADD_AND": "Engadir AND esta etiqueta á busca",
        "SEARCH_ADD_OR": "Engadir OR esta etiqueta á busca",
        "FILTER_AND": "E",
        "FILTER_OR": "OU",
        "FILTER_INVERT": "Inverter",
        "FILTER_CLEAR": "Limpar",
        "FILTER_TAG_COLUMN": "Etiqueta",
        "FILTER_NOT_COLUMN": "NON",
        "FILTER_STATS_HIDDEN": "{} elementos ocultos, {} elementos visibles",
        "FILTER_NAME_PLACEHOLDER": "Filtrar por nome de ficheiro...",
        "FILTER_EXTENSIONS_TITLE": "Amosar ficheiros por extensión",
        "FILTER_NO_EXTENSION": "(sen extensión)",
        "HISTORY_TAB": "Historial",
        "HISTORY_TABLE_HEADER": ["Nome", "Data"],
        "HISTORY_BTN_CLEAR_ALL_TOOLTIP": "Limpiar Todo",
        "HISTORY_BTN_DELETE_SELECTED_TOOLTIP": "Eliminar Seleccionados",
        "HISTORY_BTN_DELETE_OLDER_TOOLTIP": "Eliminar Antiguos",
        "HISTORY_CLEAR_ALL_TITLE": "Confirmar",
        "HISTORY_CLEAR_ALL_TEXT": "Limpar todo o historial?",
        "MAPS_TAB": "Mapas",
        "MAP_NO_SELECTION": "Ningunha foto seleccionada.",
        "MAP_NO_GPS": "Ningunha foto seleccionada ten datos GPS.",
        "MAP_LOAD_FAILED": "Non se puido cargar o mapa. Comproba a conexión a Internet.",
        "MAP_OPEN_GOOGLEMAPS": "",
        "MAP_OPEN_GOOGLEMAPS_TOOLTIP": "Abrir en Google Maps",
        "MAP_SET_LOCATION": "",
        "MAP_SET_LOCATION_TOOLTIP": "Establecer / editar localización",
        "MAP_COPY_LOCATION": "",
        "MAP_COPY_LOCATION_TOOLTIP": "Copiar unha localización seleccionada a outras fotos",
        "MAP_CLEAR_LOCATION": "",
        "MAP_CLEAR_LOCATION_TOOLTIP": "Eliminar localización GPS",
        "MAP_SELECT_GOOGLE_LOCATION_TITLE": "Escoller localización",
        "MAP_SELECT_GOOGLE_LOCATION_PROMPT": "Escolle a localización da foto que queres abrir en Google Maps:",
        "MAP_COPY_LOCATION_TITLE": "Copiar localización",
        "MAP_COPY_LOCATION_PROMPT": "Escolle a localización que queres copiar:",
        "MAP_COPY_LOCATION_ALL": "Todas as fotos seleccionadas ({})",
        "MAP_COPY_LOCATION_UNGEOLOCATED": "Só as fotos sen localización ({})",
        "MAP_COPY_LOCATION_DONE": "Localización copiada a {} foto(s).",
        "MAP_LOCATION_ASSIGNED": "Localización asignada a {} foto(s).",
        "MAP_COORDINATES_PLACEHOLDER": "Coordenadas, Plus Code ou nome dun lugar",
        "MAP_GO_TO_COORDINATES_TOOLTIP": "Centrar o mapa nestas coordenadas",
        "MAP_INVALID_COORDINATES": "Non se atoparon coordenadas nin un lugar.",
        "MAP_SEARCHING": "Buscando localización…",
        "MAP_SEARCH_NOT_FOUND": "Non se atopou ningunha localización.",
        "MAP_SEARCH_ERROR": "Fallou a busca da localización: {}",
        "MAP_SEARCH_COORDINATE": "Coordenadas buscadas — {:.6f}, {:.6f}",
        "MAP_WEBENGINE_MISSING": "O mapa require PySide6-WebEngine (QtWebEngineWidgets).",
        "MAP_GPS_WRITE_ERROR": "Non se puideron escribir datos GPS: {}",
        "MAP_GPS_READ_ERROR": "Non se puideron ler datos GPS.",
        "MAP_CLICK_TO_SET": "Fai clic no mapa para establecer a localización.",
        "MAP_EDITING_LOCATION": "Editando localización — clic para confirmar, clic dereito para cancelar.",
        "MAP_UNGEOLOCATED": "Fotos sen GPS ({}):",
        "PROPERTIES_TITLE": "Propiedades",
        "PROPERTIES_GENERAL_TAB": "Xeral",
        "PROPERTIES_METADATA_TAB": "Metadatos",
        "PROPERTIES_EXIF_TAB": "EXIF",
        "PROPERTIES_FILENAME": "Nome do Ficheiro:",
        "PROPERTIES_LOCATION": "Localización:",
        "PROPERTIES_SIZE": "Tamaño:",
        "PROPERTIES_CREATED": "Creado:",
        "PROPERTIES_MODIFIED": "Modificado:",
        "PROPERTIES_ASSIGN_EXIV_DATE": "Assign exiv date",
        "PROPERTIES_DIMENSIONS": "Dimensións:",
        "PROPERTIES_FORMAT": "Formato:",
        "PROPERTIES_MEGAPIXELS": "Megapíxeles:",
        "PROPERTIES_COLOR_DEPTH": "Profundidade da cor:",
        "BITS": "bits",
        "PROPERTIES_TABLE_HEADER": ["Propiedade", "Valor"],
        "PROPERTIES_ADD_ATTR": "Engadir Atributo",
        "PROPERTIES_ADD_ATTR_NAME": "Nome do Atributo (ex. user.comment):",
        "PROPERTIES_DELETE_ALL": "Borrar Todo",
        "PROPERTIES_ADD_ATTR_VALUE": "Valor para {}:",
        "PROPERTIES_ERROR_SET_ATTR": "Fallo ao establecer xattr: {}",
        "PROPERTIES_ERROR_ADD_ATTR": "Fallo ao engadir xattr: {}",
        "PROPERTIES_DELETE_ATTR": "Eliminar Atributo",
        "PROPERTIES_ERROR_DELETE_ATTR": "Fallo ao eliminar xattr: {}",
        "EXIV2_NOT_INSTALLED": "Libraría exiv2 non instalada. Instale python-exiv2.",
        "NO_METADATA_FOUND": "Non se atoparon metadatos (EXIF/XMP/IPTC).",
        "VIEWER_MENU_SLIDESHOW": "Presentación",
        "VIEWER_MENU_STOP_SLIDESHOW": "Deter Presentación",
        "VIEWER_MENU_START_SLIDESHOW": "Iniciar Presentación",
        "VIEWER_MENU_START_REVERSE_SLIDESHOW": "Iniciar Presentación Inversa",
        "VIEWER_MENU_STOP_REVERSE_SLIDESHOW": "Deter Presentación Inversa",
        "VIEWER_MENU_SET_INTERVAL": "Establecer Intervalo...",
        "VIEWER_MENU_ROTATE": "Xirar",
        "VIEWER_MENU_ROTATE_LEFT": "Esquerda",
        "VIEWER_MENU_ROTATE_RIGHT": "Dereita",
        "VIEWER_MENU_EXIT_FULLSCREEN": "Saír de Pantalla Completa",
        "VIEWER_MENU_ENTER_FULLSCREEN": "Pantalla Completa",
        "VIEWER_MENU_RENAME": "Renomear",
        "VIEWER_MENU_FIT_SCREEN": "Axustar á Pantalla / Tamaño Real",
        "VIEWER_MENU_SHOW_FILMSTRIP": "Amosar Tira de Imaxes",
        "VIEWER_MENU_FLIP": "Voltear",
        "VIEWER_MENU_FLIP_H": "Horizontal",
        "VIEWER_MENU_PAUSE_ANIMATION": "Pausar Animación",
        "VIEWER_MENU_RESUME_ANIMATION": "Reanudar Animación",
        "VIEWER_MENU_FLIP_V": "Vertical",
        "VIEWER_MENU_SHOW_STATUSBAR": "Amosar Barra de Estado",
        "VIEWER_MENU_TAGS": "Etiquetas rápidas",
        "VIEWER_MENU_RATING": "Valoración",
        "DELETE_RATING": "Eliminar valoración",
        "VIEWER_MENU_CROP": "Modo Recorte",
        "VIEWER_MENU_SAVE_CROP": "Gardar Selección...",
        "VIEWER_MENU_COPY_PATH": "Copiar Ruta do Ficheiro",
        "VIEWER_MENU_COPY_IMAGE": "Copiar Imaxe ao Portapapeis",
        "VIEWER_MENU_DETECT_AREAS": "Xestión de rexións",
        "VIEWER_MENU_DETECT_FACES": "Detectar caras",
        "VIEWER_MENU_DETECT_PETS": "Detectar mascotas",
        "VIEWER_MENU_ADD_FACE": "Engadir cara",
        "VIEWER_MENU_ADD_PET": "Engadir mascota",
        "VIEWER_MENU_ADD_BODY": "Engadir corpo",
        "VIEWER_MENU_ADD_OBJECT": "Engadir obxecto",
        "VIEWER_MENU_ADD_LANDMARK": "Engadir lugar",
        "VIEWER_MENU_MANIPULATE": "Manipular vista",
        "VIEWER_MENU_ZOOM": "Zoom",
        "VIEWER_MENU_ZOOM_IN": "Achegar",
        "VIEWER_MENU_ZOOM_OUT": "Afastar",
        "VIEWER_MENU_COMPARE": "Modo Comparación",
        "VIEWER_MENU_COMPARE_1": "Vista Única",
        "VIEWER_MENU_COMPARE_2": "2 Imaxes",
        "VIEWER_MENU_COMPARE_4": "4 Imaxes",
        "VIEWER_MENU_LINK_PANES": "Vincular Paneis",
        "SAVE_CROP_TITLE": "Gardar Imaxe Recortada",
        "SAVE_CROP_FILTER": "Imaxes (*.jpg *.jpeg *.png *.bmp *.webp)",
        "SLIDESHOW_INTERVAL_TITLE": "Intervalo da Presentación",
        "SLIDESHOW_INTERVAL_TEXT": "Segundos:",
        "CONTEXT_MENU_VIEW": "Ver",
        "CONTEXT_MENU_OPEN": "Abrir",
        "CONTEXT_MENU_OPEN_SEARCH_LOCATION": "Abrir e buscar na localización",
        "CONTEXT_MENU_OPEN_DEFAULT_APP": "Abrir localización con Dolphin",
        "CONTEXT_MENU_OPEN_WITH_DOLPHIN": "Abrir con Dolphin",
        "REVERSE_IMAGE_SEARCH": "Busca inversa de imaxes",
        "REVERSE_IMAGE_SEARCH_ALL": "Todos os dispoñibles",
        "REVERSE_IMAGE_SEARCH_BING": "Bing",
        "REVERSE_IMAGE_SEARCH_GOOGLE": "Google",
        "REVERSE_IMAGE_SEARCH_TINEYE": "TinEye",
        "REVERSE_IMAGE_SEARCH_YANDEX": "Yandex",
        "WIKIPEDIA_SEARCHING": "Buscando…",
        "MAP_READING_GPS": "Lendo datos GPS…",
        "DONT_ASK_AGAIN": "Non volver preguntar",
        "REVERSE_IMAGE_SEARCH_CONFIRM": "A imaxe subirase a un aloxamento temporal público (uguu.se) para que os buscadores poidan lela. Continuar?",
        "CONTEXT_MENU_OPEN_BAGHEERAVIEW": "Abrir localización con BagheeraView",
        "CONTEXT_MENU_MOVE_TO": "Mover a...",
        "CONTEXT_MENU_COPY_TO": "Copiar a...",
        "CONTEXT_MENU_ROTATE": "Xirar",
        "CONTEXT_MENU_ROTATE_LEFT": "Esquerda",
        "CONTEXT_MENU_ROTATE_RIGHT": "Dereita",
        "CONTEXT_MENU_TRASH": "Mover á Papeleira",
        "CONTEXT_MENU_CLIPBOARD": "Portapapeis",
        "CONTEXT_MENU_COPY_FILE": "Copiar URL do Ficheiro",
        "CONTEXT_MENU_COPY_DIR": "Copiar Ruta do Directorio",
        "CONTEXT_MENU_PROPERTIES": "Propiedades",
        "CONTEXT_MENU_FULLSCREEN_VIEWER": "Abrir con Visor a Pantalla Completa",
        "CONTEXT_MENU_NO_APPS_FOUND": "Non se atoparon aplicacións",
        "CONTEXT_MENU_REGENERATE": "Rexenerar Miniatura",
        "CONTEXT_MENU_ERROR_LISTING_APPS": "Erro listando aplicacións",
        "CONTEXT_MENU_RENAME": "Renomear...",
        "CONTEXT_MENU_DELETE": "Borrar",
        "CONTEXT_MENU_SELECT_ALL": "Seleccionar Todo",
        "CONTEXT_MENU_SELECT_NONE": "Non Seleccionar Nada",
        "CONTEXT_MENU_INVERT_SELECTION": "Inverter Selección",
        "CONFIRM_OVERWRITE_TITLE": "Confirmar Sobrescritura",
        "CONFIRM_OVERWRITE_TEXT": "O ficheiro xa existe no destino:\n{}\n\nDesexas "
        "sobrescribilo?",
        "ERROR_MOVE_FILE": "Non se puido mover o ficheiro: {}",
        "ERROR_COPY_FILE": "Non se puido copiar o ficheiro: {}",
        "MOVED_TO": "Movido a {}",
        "FS_WATCHER_TOOLTIP": "Monitor do Sistema de Ficheiros (monitoreando "
        "directorios activos)",
        "COPIED_TO": "Copiado a {}",
        "ERROR_ROTATE_IMAGE": "Non se puido xirar a imaxe: {}",
        "UNSAFE_IMAGE_MODIFICATION": "Non se pode xirar ou virar esta imaxe "
        "de forma segura. O ficheiro non se modificou:\n{}",
        "ERROR_MODIFY_IMAGE": "Non se puido modificar a imaxe de forma segura. "
        "O ficheiro orixinal non se modificou:\n{}",
        "PREPARING_QUERY": "Preparando consulta...",
    }
}


# Determine which language to use for UI strings
def _get_current_language():
    """Determines the language to use for UI strings based on environment."""
    lang = os.getenv("BAGHEERA_LANG") or APP_CONFIG.get("language", DEFAULT_LANGUAGE)

    if lang == "system":
        sys_lang = os.getenv("LANG")
        if sys_lang:
            # LANG is usually something like 'en_US.UTF-8'
            lang = sys_lang[0:2].lower()
        else:
            lang = FALLBACK_LANGUAGE

    # If the resolved language is not supported by our translation dictionaries,
    # fallback to English.
    return lang if lang in _UI_TEXTS else FALLBACK_LANGUAGE


CURRENT_LANGUAGE = _get_current_language()


class _UITextsProxy:
    """
    A proxy class to access UI strings from the _UI_TEXTS dictionary.

    This allows using `UITexts.SOME_STRING` syntax, which dynamically fetches
    the string for the CURRENT_LANGUAGE, with a fallback to the DEFAULT_LANGUAGE.
    This makes the rest of the application code independent of the language management
    logic.
    """
    def __getattr__(self, name):
        # Get the dictionary for the current language, or fallback to the default.
        lang_texts = _UI_TEXTS.get(CURRENT_LANGUAGE, _UI_TEXTS[FALLBACK_LANGUAGE])
        # Get the specific string. If not found in the current language,
        # try the default language.
        text = lang_texts.get(name)
        if text is None:
            default_texts = _UI_TEXTS[FALLBACK_LANGUAGE]
            # Return a placeholder if not found anywhere
            text = default_texts.get(name, f"_{name}_")
        return text


# Create a single instance to be used throughout the application.
UITexts = _UITextsProxy()
