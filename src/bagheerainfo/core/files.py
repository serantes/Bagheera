"""Writing the files of the user: settings, history, layouts, exports..."""
import contextlib
import os


@contextlib.contextmanager
def replace_file(path, binary=False):
    """Write a file that takes the place of another once it is complete.

    Opening a file to write it empties it first: a full disk, an error in
    the data or the end of the session in the middle of it lost what it had.

    Args:
        path (str | os.PathLike): The file. A link keeps pointing to it.
        binary (bool): Write bytes instead of text.

    Yields:
        IO: Where the new content is written; text goes in UTF-8.

    Raises:
        OSError: The file could not be written; it is as it was.
    """
    # Here: loading it took a twentieth of the start of Bagheera Search, which
    # seldom writes a file.
    import tempfile
    path = os.path.realpath(path)
    try:
        mode = os.stat(path).st_mode & 0o7777
    except FileNotFoundError:
        umask = os.umask(0)
        os.umask(umask)
        mode = 0o666 & ~umask
    handle, temporary = tempfile.mkstemp(
        dir=os.path.dirname(path), prefix=f".{os.path.basename(path)[:64]}.")
    try:
        with (os.fdopen(handle, "wb") if binary
              else os.fdopen(handle, "w", encoding="utf-8")) as file:
            yield file
        with contextlib.suppress(OSError):  # Some mounts have no modes.
            os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise
