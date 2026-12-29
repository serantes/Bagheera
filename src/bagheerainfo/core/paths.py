"""
Configuration and data folders shared by the Bagheera applications.

The folders follow the XDG Base Directory specification and can be replaced
with the ``BAGHEERA_CONFIG_DIR`` and ``BAGHEERA_DATA_DIR`` environment
variables (set by the ``--config-dir`` and ``--data-dir`` command line
options of the applications). Every application of the suite uses the same
two folders, whichever of them are installed; each one has its own
configuration file there.

Until version 2.0.0 each application had its own folder:
migrate_legacy_dirs moves their contents to the shared ones.

Only the standard library is used: the folders are read before any
application module is imported.

Functions:
    migrate_legacy_dirs: Move the contents of the folders of old versions.
    config_dir: Folder of the configuration files of the suite.
    data_dir: Folder of the caches and the data of the suite.
    models_dir: Folder of the downloaded detection models.
    tag_info_path: The tag information store.
    harvest_path: The cache of the names read from the Baloo index.
    names_table_path: The names of the entities and the harvest, by name.
    plugins_dir: Folder of the plugins of the information cards.
"""
import os
import sys

SUITE_DIR = "bagheera"
ORGANIZATION_DIR = "iserantes"

CONFIG_DIR_ENV = "BAGHEERA_CONFIG_DIR"
DATA_DIR_ENV = "BAGHEERA_DATA_DIR"

_LEGACY_DATA_HOME = "~/.local/share"

# Folders of each application up to version 1.5, in ORGANIZATION_DIR.
_LEGACY_CONFIG_DIRS = ("bagheeraview", "bagheeragui", "bagheeratags",
                       "bagheeramanager")
_LEGACY_DATA_DIR = "bagheeraview"
# That of Bagheera Search, which did not follow XDG_CONFIG_HOME.
_LEGACY_SEARCH_CONFIG_DIR = "~/.config/bagheerasearch"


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
                        ORGANIZATION_DIR, SUITE_DIR)


def _has_data(home):
    """Tell if a base folder has the data of the suite, already moved or not.

    Both count, so the folder is the same before and after
    migrate_legacy_dirs: some modules compute their paths on import.
    """
    return any(os.path.isdir(os.path.join(home, ORGANIZATION_DIR, name))
               for name in (SUITE_DIR, _LEGACY_DATA_DIR))


def default_data_dir():
    """Return the data folder used when no other one is chosen."""
    home = _xdg_home("XDG_DATA_HOME", _LEGACY_DATA_HOME)
    # Up to version 1.3.2 the data were kept in ~/.local/share whatever
    # XDG_DATA_HOME said: keep using them until the XDG folder exists, so
    # the caches are not built again and nothing seems lost.
    legacy_home = os.path.expanduser(_LEGACY_DATA_HOME)
    if not _has_data(home) and _has_data(legacy_home):
        home = legacy_home
    return os.path.join(home, ORGANIZATION_DIR, SUITE_DIR)


def _move_contents(source, target):
    """Move what a folder holds to another one, and remove it if left empty.

    Nothing is replaced: what the target already has stays in the source.
    Each entry is renamed, so several applications can do it at once and an
    entry is never half moved.
    """
    try:
        names = os.listdir(source)
        os.makedirs(target, exist_ok=True)
    except OSError:
        return
    for name in names:
        destination = os.path.join(target, name)
        if os.path.lexists(destination):
            continue
        try:
            os.rename(os.path.join(source, name), destination)
        except FileNotFoundError:
            pass  # Another application has just moved it.
        except OSError as error:
            print(f"Warning: could not move {os.path.join(source, name)} "
                  f"to {target}: {error}", file=sys.stderr)
    try:
        os.rmdir(source)
    except OSError:
        pass


def migrate_legacy_dirs():
    """Move the contents of the folders of old versions to the shared ones.

    The applications call it when they start, before they read anything.
    Only the default folders are moved, never those chosen by the user.
    """
    config_home = os.path.join(_xdg_home("XDG_CONFIG_HOME", "~/.config"),
                               ORGANIZATION_DIR)
    for name in _LEGACY_CONFIG_DIRS:
        _move_contents(os.path.join(config_home, name), default_config_dir())
    _move_contents(os.path.expanduser(_LEGACY_SEARCH_CONFIG_DIR),
                   default_config_dir())
    # Each data folder is renamed where it is (see default_data_dir): moving
    # gigabytes of caches to another file system would take too long.
    for home in (_xdg_home("XDG_DATA_HOME", _LEGACY_DATA_HOME),
                 os.path.expanduser(_LEGACY_DATA_HOME)):
        base = os.path.join(home, ORGANIZATION_DIR)
        _move_contents(os.path.join(base, _LEGACY_DATA_DIR),
                       os.path.join(base, SUITE_DIR))


def config_dir():
    """Return the folder of the configuration files."""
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


def names_table_path():
    """Return the cache of the names that Bagheera Search looks for."""
    return os.path.join(data_dir(), "names_table.mdb")


def plugins_dir():
    """Return the folder of the plugins of the information cards."""
    return os.path.join(data_dir(), "plugins")
