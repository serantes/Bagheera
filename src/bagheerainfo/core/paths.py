"""
Configuration and data folders shared by the Bagheera applications.

The folders follow the XDG Base Directory specification and can be replaced
with the ``BAGHEERA_CONFIG_DIR`` and ``BAGHEERA_DATA_DIR`` environment
variables (set by the ``--config-dir`` and ``--data-dir`` command line
options of the applications). The data of the suite (the tag information
store, the caches) live in the folder of Bagheera Image Viewer, so every
application finds the same data whichever of them is installed.

Only the standard library is used: the folders are read before any
application module is imported.

Functions:
    config_dir: Folder of the configuration of Bagheera Image Viewer.
    data_dir: Folder of the caches and the data of the suite.
    models_dir: Folder of the downloaded detection models.
    tag_info_path: The tag information store.
    harvest_path: The cache of the names read from the Baloo index.
"""
import os

PROG_ID = "bagheeraview"
ORGANIZATION_DIR = "iserantes"

CONFIG_DIR_ENV = "BAGHEERA_CONFIG_DIR"
DATA_DIR_ENV = "BAGHEERA_DATA_DIR"

_LEGACY_DATA_HOME = "~/.local/share"


def _normalize(path):
    return os.path.abspath(os.path.expanduser(path))


def _xdg_home(variable, default):
    """Return an XDG base folder; relative values are invalid and ignored."""
    value = os.environ.get(variable, "")
    return value if os.path.isabs(value) else os.path.expanduser(default)


def _override(variable):
    value = os.environ.get(variable, "").strip()
    return _normalize(value) if value else None


def default_config_dir():
    """Return the configuration folder used when no other one is chosen."""
    return os.path.join(_xdg_home("XDG_CONFIG_HOME", "~/.config"),
                        ORGANIZATION_DIR, PROG_ID)


def default_data_dir():
    """Return the data folder used when no other one is chosen."""
    xdg = os.path.join(_xdg_home("XDG_DATA_HOME", _LEGACY_DATA_HOME),
                       ORGANIZATION_DIR, PROG_ID)
    # Up to version 1.3.2 the data were kept in ~/.local/share whatever
    # XDG_DATA_HOME said: keep using them until the XDG folder exists, so
    # the caches are not built again and nothing seems lost.
    legacy = os.path.join(os.path.expanduser(_LEGACY_DATA_HOME),
                          ORGANIZATION_DIR, PROG_ID)
    if xdg != legacy and not os.path.isdir(xdg) and os.path.isdir(legacy):
        return legacy
    return xdg


def config_dir():
    """Return the folder of the configuration file."""
    return _override(CONFIG_DIR_ENV) or default_config_dir()


def data_dir():
    """Return the folder of the caches and the data of the suite."""
    return _override(DATA_DIR_ENV) or default_data_dir()


def models_dir():
    """Return the folder of the downloaded detection models.

    The models do not depend on the images or the settings, so every data
    folder shares those of the default one instead of downloading them again.
    """
    return default_data_dir()


def tag_info_path():
    """Return the LMDB environment of the tag information and entities."""
    return os.path.join(data_dir(), "tag_information")


def harvest_path():
    """Return the cache of the names read from the Baloo index."""
    return os.path.join(data_dir(), "names_harvest.json")
