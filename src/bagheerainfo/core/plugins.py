"""
Plugins of the information cards: programs that look for a name.

A plugin is a file of the folder of the plugins that can be run: a script in
any language, whose first line says what runs it (``#!/usr/bin/env python3``),
or any other program. It gets the name as its only argument and writes:

* to its standard output, the text for the card, in Markdown and UTF-8;
* to its standard error, what went wrong, or any other notice.

Its exit code tells whether it failed: many programs write notices to their
standard error without having failed. If it is not 0, the output is not used.

Making the list of the plugins runs none of them. They are run by
bagheerainfo.gui.plugin_dialog.

Classes:
    Plugin: A plugin of the folder.
    Answer: What a plugin answered.

Functions:
    is_ignored: Return whether a file is not for the plugins.
    list_plugins: Return the plugins there are.
    interpreter: Return what runs a script.
    read_answer: Return what the output of a plugin means.
    read_files: Return the files of the folder, for a backup.
    write_file: Put back a file of the folder.
    remove_file: Remove a file of the folder.
"""
import logging
import os
from collections import Counter
from dataclasses import dataclass

from .files import replace_file
from .paths import plugins_dir

logger = logging.getLogger(__name__)

#: The folder of the plugins (it follows BAGHEERA_DATA_DIR, see paths).
PLUGINS_DIR = plugins_dir()

#: Most bytes of all the files that a backup keeps. A backup is read whole
#: into memory, and one that is too big cannot be restored.
MAX_BACKUP_SIZE = 50 * 1024 * 1024

# The kernel reads no more of the line that says what runs a script.
_MAX_FIRST_LINE = 256

#: How a plugin ended (Answer.status).
FOUND = "found"
NOTHING = "nothing"  # It did not fail, but wrote no result.
FAILED = "failed"  # Its exit code is not 0.
CRASHED = "crashed"  # A signal ended it.
NOT_STARTED = "not_started"
TOO_BIG = "too_big"  # Its result was too long, and it was ended.


@dataclass(frozen=True)
class Plugin:
    """A plugin of the folder.

    Attributes:
        name (str): What the user sees: the name of the file without its
            extension, or with it if other plugins have the same name.
        path (str): The file.
        runnable (bool): False for a script without execution permission.
    """

    name: str
    path: str
    runnable: bool = True


@dataclass(frozen=True)
class Answer:
    """What a plugin answered.

    Attributes:
        status (str): FOUND, NOTHING, FAILED, CRASHED, NOT_STARTED or
            TOO_BIG.
        text (str): The Markdown for the card; empty if it is not FOUND.
        messages (str): What it wrote to its standard error, or why it did
            not start.
        code (int): Its exit code, or the signal that ended it.
    """

    status: str
    text: str = ""
    messages: str = ""
    code: int = 0


def is_ignored(path):
    """Return whether a file is hidden, a copy of an editor or a cache.

    Args:
        path (str): Its path in the folder of the plugins.
    """
    return any(name.startswith(".") or name.endswith("~")
               or name == "__pycache__" for name in path.split(os.sep))


def interpreter(path):
    """Return what runs a script, as its first line says.

    Args:
        path (str): The file.

    Returns:
        str | None: What follows ``#!``, empty if the file does not start
        with it; None if the file cannot be read.
    """
    try:
        with open(path, "rb") as file:
            line = file.readline(_MAX_FIRST_LINE)
    except OSError:
        return None
    if not line.startswith(b"#!"):
        return ""
    # A carriage return is part of the name of the program, which is then
    # not found: it is left for the user to see it.
    return line[2:].decode("utf-8", "replace").strip(" \t\n")


def list_plugins():
    """Return the plugins of the folder, sorted by name.

    A script without execution permission is there too, so that the user is
    told; the other files, such as those that a plugin reads, are not. The
    subfolders are not looked into.

    Returns:
        list[Plugin]: The plugins.
    """
    try:
        file_names = os.listdir(PLUGINS_DIR)
    except FileNotFoundError:
        return []
    except OSError:
        logger.warning("Could not read %s", PLUGINS_DIR, exc_info=True)
        return []
    found = {}
    for file_name in file_names:
        path = os.path.join(PLUGINS_DIR, file_name)
        if is_ignored(file_name) or not os.path.isfile(path):
            continue
        runnable = os.access(path, os.X_OK)
        if runnable or interpreter(path):
            found[file_name] = runnable
    names = Counter(os.path.splitext(file_name)[0] for file_name in found)
    plugins = []
    for file_name, runnable in found.items():
        name = os.path.splitext(file_name)[0]
        plugins.append(Plugin(name if names[name] == 1 else file_name,
                              os.path.join(PLUGINS_DIR, file_name), runnable))
    return sorted(plugins, key=lambda plugin: (plugin.name.casefold(),
                                               plugin.path))


def _decode(data):
    """Return the text that a program wrote, without what Windows adds."""
    return data.decode("utf-8-sig", "replace").replace("\r\n", "\n")


def read_answer(code, output, messages):
    """Return what the output of a plugin that ended by itself means.

    Args:
        code (int): Its exit code.
        output (bytes): What it wrote to its standard output.
        messages (bytes): What it wrote to its standard error.

    Returns:
        Answer: FOUND, NOTHING or FAILED.
    """
    text = _decode(output)
    messages = _decode(messages).strip()
    if code:
        return Answer(FAILED, messages=messages, code=code)
    if not text.strip():
        return Answer(NOTHING, messages=messages)
    return Answer(FOUND, text, messages)


# --- Backups ------------------------------------------------------------

def read_files():
    """Return the files of the folder and its subfolders, for a backup.

    Not only the plugins: a script may need other files. The hidden ones,
    the copies of the editors and the caches of Python are not wanted.

    Returns:
        tuple[dict[str, bytes], set[str], list[str]]: The contents of each
        file, by its path in the folder; which of them can be run; and the
        files that a backup would lack, because they do not fit in
        MAX_BACKUP_SIZE, cannot be read or are in a linked folder.
    """
    contents = {}
    executables = set()
    left_out = []

    def on_error(error):
        if not isinstance(error, FileNotFoundError):
            left_out.append(error.filename)

    room = MAX_BACKUP_SIZE
    for folder, subfolders, file_names in os.walk(PLUGINS_DIR, onerror=on_error):
        subfolders[:] = sorted(
            name for name in subfolders if not is_ignored(name))
        left_out += [path for path in (
            os.path.join(folder, name) for name in subfolders)
            if os.path.islink(path)]
        for file_name in sorted(file_names):
            path = os.path.join(folder, file_name)
            if is_ignored(file_name) or not os.path.isfile(path):
                continue
            try:
                with open(path, "rb") as file:
                    content = file.read(room + 1)
            except OSError:
                logger.warning("Could not read %s", path, exc_info=True)
                left_out.append(path)
                continue
            if len(content) > room:
                left_out.append(path)
                continue
            room -= len(content)
            name = os.path.relpath(path, PLUGINS_DIR)
            contents[name] = content
            if os.access(path, os.X_OK):
                executables.add(name)
    return contents, executables, left_out


def write_file(name, content, executable):
    """Put back a file of the folder, replacing the one there.

    A link is replaced by the file, instead of changing what it points to,
    which is not in the folder.

    Args:
        name (str): Its path in the folder.
        content (bytes): What it has.
        executable (bool): Whether it can be run.

    Raises:
        OSError: It could not be written.
    """
    path = os.path.join(PLUGINS_DIR, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.islink(path):
        os.unlink(path)
    with replace_file(path, binary=True) as file:
        file.write(content)
    mode = os.stat(path).st_mode & 0o777
    # Whoever can read it can run it.
    os.chmod(path, mode | (mode & 0o444) >> 2 if executable
             else mode & ~0o111)


def remove_file(name):
    """Remove a file of the folder; of a link, only the link.

    Args:
        name (str): Its path in the folder.

    Raises:
        OSError: It could not be removed.
    """
    os.unlink(os.path.join(PLUGINS_DIR, name))
