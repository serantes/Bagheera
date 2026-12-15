"""
Configuration and data folders, and the options that choose them.

The folders follow the XDG Base Directory specification and can be replaced
with the ``--config-dir`` and ``--data-dir`` command line options, or with
the ``BAGHEERA_CONFIG_DIR`` and ``BAGHEERA_DATA_DIR`` environment variables.
The options set the variables, so the processes started by the application
and the tools of the suite use the same folders.

The application constants are computed when they are imported, so the
options must be read before the application is imported: this module only
uses the standard library (and the Qt-free translation helpers), and
bagheeraview.cli reads them here first. The folders themselves are computed
by bagheerainfo.core.paths, shared by every application of the suite.

Functions:
    config_dir: Folder of the configuration file.
    data_dir: Folder of the caches and the data of the application.
    models_dir: Folder of the downloaded detection models.
    extract_dir_options: Remove the folder options from the arguments.
    apply_dir_options: The same, setting the environment variables.
"""
import os

from bagheerainfo.core.paths import (  # noqa: F401 - part of this module's API
    CONFIG_DIR_ENV, DATA_DIR_ENV, ORGANIZATION_DIR, SUITE_DIR, _normalize,
    config_dir, data_dir, default_config_dir, default_data_dir, models_dir)

from .core.i18n import i18nc

# Command line option of each environment variable.
DIR_OPTIONS = {
    "--config-dir": CONFIG_DIR_ENV,
    "--data-dir": DATA_DIR_ENV,
}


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
