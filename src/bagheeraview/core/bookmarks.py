"""
Records of the file of bookmarks.

The file is a list in the order of the tree, where each folder goes before
what it holds. A bookmark in a folder has its path in "folder", as a list of
names from the top level; the one of a folder itself is the only field of its
own record. ("group" is the grouping of the thumbnails.)
"""
FOLDER_KEY = "folder"


def is_folder_record(record):
    """Return whether a record is a folder and not a bookmark."""
    return FOLDER_KEY in record and "query" not in record


def folder_path(record):
    """Return the path of the folder of a record as a tuple of names.

    Returns:
        tuple[str, ...] | None: Empty at the top level, None if the path is
        not valid.
    """
    path = record.get(FOLDER_KEY, [])
    if not isinstance(path, list) or not all(
            isinstance(name, str) and name.strip() for name in path):
        return None
    return tuple(path)
