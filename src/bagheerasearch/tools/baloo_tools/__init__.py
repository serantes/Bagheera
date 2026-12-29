from .baloo_tools import BalooTools, FILE_TYPES  # noqa: F401 - re-exported

# Singleton instance to avoid recreating BalooTools (and its LMDB environment)
# for every property lookup on each file.
_tools: BalooTools = None


def _get_tools() -> BalooTools:
    """Lazily creates and caches the BalooTools singleton."""
    global _tools
    if _tools is None:
        _tools = BalooTools()
    return _tools


def is_indexed_path(path: str) -> bool:
    """Whether the Baloo index has a path (see file_show.is_indexed_path);
    True when the index cannot be read."""
    import lmdb
    from .file_show import is_indexed_path as is_indexed
    try:
        return is_indexed(path, _get_tools())
    except (lmdb.Error, OSError):
        return True


def top_folders() -> list:
    """Return the folders that hold every file of the index (see
    file_show.top_folders)."""
    from .file_show import top_folders as read_top_folders
    return read_top_folders(_get_tools())


def has_folder_id(path: str) -> bool:
    """Simplified interface for the library."""
    return _get_tools().has_folder_id(path)


def get_dates(file_id: int, changed: bool = True, modified: bool = True) -> dict:
    """Simplified interface for the library."""
    return _get_tools().get_dates(file_id, changed, modified)


def get_mtimes(file_ids: list) -> list:
    """Simplified interface for the library."""
    return _get_tools().get_mtimes(file_ids)


def get_newest_day(files: int, most: int) -> str | None:
    """Simplified interface for the library."""
    return _get_tools().get_newest_day(files, most)


def get_range_counts(name: str, accepts):
    """Simplified interface for the library."""
    return _get_tools().get_range_counts(name, accepts)


def has_slow_mime_type(words: list) -> bool:
    """Simplified interface for the library."""
    return _get_tools().has_slow_mime_type(words)


def get_docterms(file_id: int) -> str:
    """Simplified interface for the library."""
    return _get_tools().get_docterms(file_id)


def get_info(file_id: int) -> dict:
    """Simplified interface for the library."""
    return _get_tools().get_info(file_id)


def get_properties(file_id: int, keys=None) -> dict:
    """Simplified interface for the library."""
    return _get_tools().get_properties(file_id, keys)


def get_mime_type(file_id: int) -> dict:
    """Simplified interface for the library."""
    return _get_tools().get_mime_type(file_id)


def get_resolution(file_id: int) -> tuple[int, int]:
    """Simplified interface for the library."""
    return _get_tools().get_resolution(file_id)


def get_tags(file_id: int) -> dict:
    """Simplified interface for the library."""
    return _get_tools().get_tags(file_id)


def indexed_tags(paths) -> dict:
    """Return ``{path: tags}`` of the files that are in the index (see
    file_show.indexed_tags)."""
    from .file_show import indexed_tags as read_indexed_tags
    return read_indexed_tags(paths, _get_tools())


def get_original_tags(file_id: int) -> tuple:
    """Simplified interface for the library."""
    return _get_tools().get_original_tags(file_id)


def list_tags() -> list:
    """List all indexed Baloo tags."""
    return _get_tools().list_tags()


def get_xattr_value(file_id: int):
    """Simplified interface for the library."""
    return _get_tools().get_xattr_value(file_id)


def get_value_keys(file_ids: list, needs: dict) -> list:
    """Simplified interface for the library."""
    return _get_tools().get_value_keys(file_ids, needs)


def get_xattr_terms(file_id: int, comments: bool = True) -> dict:
    """Simplified interface for the library."""
    return _get_tools().get_xattr_terms(file_id, comments)
