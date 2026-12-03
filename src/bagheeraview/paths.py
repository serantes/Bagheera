"""
Configuration and data folders of Bagheera Image Viewer.

The folders follow the XDG Base Directory specification and can be replaced
with the ``--config-dir`` and ``--data-dir`` command line options, or with
the ``BAGHEERA_CONFIG_DIR`` and ``BAGHEERA_DATA_DIR`` environment variables.
The options set the variables, so the processes started by the application
and the tools of the suite use the same folders.

The application constants are computed when they are imported, so the
options must be read before the application is imported: this module only
uses the standard library (and the Qt-free translation helpers), and
bagheeraview.cli reads them here first.

Functions:
    config_dir: Folder of the configuration file.
    data_dir: Folder of the caches and the data of the application.
    models_dir: Folder of the downloaded detection models.
    extract_dir_options: Remove the folder options from the arguments.
    apply_dir_options: The same, setting the environment variables.
"""
import os

from .core.i18n import i18nc

PROG_ID = "bagheeraview"
ORGANIZATION_DIR = "iserantes"

CONFIG_DIR_ENV = "BAGHEERA_CONFIG_DIR"
DATA_DIR_ENV = "BAGHEERA_DATA_DIR"

# Command line option of each environment variable.
DIR_OPTIONS = {
    "--config-dir": CONFIG_DIR_ENV,
    "--data-dir": DATA_DIR_ENV,
}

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
    """Return the folder of the caches and the data of the application."""
    return _override(DATA_DIR_ENV) or default_data_dir()


def models_dir():
    """Return the folder of the downloaded detection models.

    The models do not depend on the images or the settings, so every data
    folder shares those of the default one instead of downloading them again.
    """
    return default_data_dir()


def _requires_folder(option):
    return i18nc("@info:shell", "%1 requires a folder", option)


def extract_dir_options(args):
    """Remove the folder options from command line arguments.

    Both ``--data-dir PATH`` and ``--data-dir=PATH`` are accepted; when an
    option is repeated, the last one wins.

    Args:
        args (list[str]): Arguments, without the program name.

    Returns:
        tuple: ``(remaining, overrides)``: the other arguments, in their
        order, and a dict mapping each environment variable to the absolute
        folder given for it.

    Raises:
        ValueError: An option has no value or an empty one.
    """
    remaining, overrides = [], {}
    i = 0
    while i < len(args):
        name, sep, value = args[i].partition("=")
        if name not in DIR_OPTIONS:
            remaining.append(args[i])
            i += 1
            continue
        if not sep:
            if i + 1 >= len(args):
                raise ValueError(_requires_folder(name))
            value = args[i + 1]
            i += 1
        i += 1
        if not value.strip():
            raise ValueError(_requires_folder(name))
        overrides[DIR_OPTIONS[name]] = _normalize(value.strip())
    return remaining, overrides


def apply_dir_options(args):
    """Read the folder options and set their environment variables.

    Args:
        args (list[str]): Arguments, without the program name.

    Returns:
        list[str]: The arguments without the folder options.

    Raises:
        ValueError: An option has no value or an empty one.
    """
    remaining, overrides = extract_dir_options(args)
    os.environ.update(overrides)
    return remaining
