"""The library with the Baloo wrapper: where it is, and loading it ahead.

Loading it, with those of Qt and KDE it needs, takes longer than most
searches.
"""
import os
import sys

LIBRARY_NAME = "libbaloo_wrapper.so"


def find_library() -> str:
    """Return the path of the library.

    Raises:
        FileNotFoundError: It is not in any of the folders looked in.
    """
    if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
        folders = [os.path.join(getattr(sys, '_MEIPASS'), 'lib')]
    else:
        folders = [os.path.join(os.path.dirname(os.path.abspath(__file__)), "search_lib")]
    if sys.prefix != sys.base_prefix:
        folders += [os.path.join(sys.prefix, "lib64"), os.path.join(sys.prefix, "lib")]
    folders += ["/lib64", "/lib", "/usr/lib64", "/usr/lib",
                "/usr/local/lib64", "/usr/local/lib"]
    for folder in folders:
        path = os.path.join(folder, LIBRARY_NAME)
        if os.path.exists(path):
            return path
    raise FileNotFoundError(
        f"ERROR: Baloo wrapper '{LIBRARY_NAME}' not found at {folders}")


def load_ahead() -> None:
    """Load the library in another thread, while this one does the rest of
    the start: it is there when BagheeraSearcher loads it."""
    # The system loads one library at a time: the modules of the search that
    # are one go first, or they would wait for this one.
    import bisect  # noqa: F401
    import ctypes
    import threading
    import unicodedata  # noqa: F401
    import lmdb  # noqa: F401

    try:
        path = os.fsencode(find_library())
        # Not ctypes.CDLL, which stops the other threads while it loads.
        dlopen = ctypes.CDLL(None).dlopen
    except (OSError, AttributeError):
        return  # BagheeraSearcher tells it.
    dlopen.argtypes = [ctypes.c_char_p, ctypes.c_int]
    dlopen.restype = ctypes.c_void_p
    # Not a daemon: the process cannot end in the middle of the loading.
    threading.Thread(target=dlopen, args=(path, os.RTLD_NOW)).start()
