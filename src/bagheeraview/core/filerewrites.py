"""
The images whose metadata was written, for what Bagheera knows of them.

Writing the metadata inside an image changes its size, its change time and the
digest of its contents, but not its pixels. What was calculated from the pixels
or decided by the user is still valid, but it is stored with the old state of
the file, so it would be calculated again and the ignored pairs, forgotten.

Classes:
    FileState: What tells whether a file has changed.
    FileRewrite: A file before and after writing its metadata.

Functions:
    file_digest: The digest of the contents of a file.
    has_same_contents: Whether a file of an ignored pair is still the same.
    follow_rewrites: Update an ignored pair after writing its files.
    ignored_pairs_of: The ignored pairs of a file that will be written.
    keep_ignored_pairs: Update them after writing it.
    keep_calculated_data: Keep the rest of what is known of many files.
    use_duplicate_cache, forget_duplicate_cache: Tell which object has the
        database open in this process.

See also:
    duplicatecache.DuplicateCache.keep_rewritten_files and
    embeddingcache.keep_rewritten_embeddings, for many files at once.
"""
import hashlib
import logging
import os
import threading
import weakref
from contextlib import contextmanager
from typing import NamedTuple

from .pairrecords import join_pair, split_pair

logger = logging.getLogger(__name__)

# A weak reference to the DuplicateCache that has the database open. LMDB does
# not allow to open it again in the same process.
_duplicate_cache = None
# One thread at a time opens the database when there is none.
_open_lock = threading.Lock()
_MAP_SIZE = 50 * 1024 * 1024 * 1024  # As in DuplicateCache.


class FileState(NamedTuple):
    """What tells whether a file has changed."""
    dev: int
    inode: int
    mtime_ns: int
    ctime_ns: int
    size: int

    @classmethod
    def of(cls, stat_info):
        """Return the state in a result of os.stat()."""
        return cls(stat_info.st_dev, stat_info.st_ino, stat_info.st_mtime_ns,
                   stat_info.st_ctime_ns, stat_info.st_size)

    @classmethod
    def from_stamp(cls, stamp):
        """Return the state written in a stamp."""
        return cls(*map(int, stamp.split(",")))

    @property
    def stamp(self):
        """The state as it is stored with the ignored pairs and the vectors."""
        return ",".join(map(str, self))

    @property
    def content_stamp(self):
        """The same without the change time, which a tag changes too."""
        return f"{self.dev},{self.inode},{self.mtime_ns},{self.size}"


class FileRewrite(NamedTuple):
    """A file before and after writing its metadata."""
    path: str
    before: FileState
    old_digest: str
    after: FileState
    new_digest: str


def file_digest(path):
    """Return the SHA-256 digest of the contents of a file, in hexadecimal."""
    with open(path, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def has_same_contents(old_stamp, new_stamp, digest, read_digest):
    """Return whether a file of an ignored pair has the same contents.

    Another device or inode does not mean other contents: a disk may get
    another number when it is mounted again, some file systems (exFAT,
    network folders) also number their files again, and a copy that
    replaces a file has another inode.

    Args:
        old_stamp (str): The stored stamp (see FileState).
        new_stamp (str): The current one.
        digest (str | None): The stored digest of its contents.
        read_digest (Callable[[], str]): Reads the file and returns the
            current digest.

    Returns:
        bool: Whether the pair is still valid for this file.
    """
    if old_stamp == new_stamp:
        return True
    _dev, _inode, *old = old_stamp.split(',')
    _dev, _inode, *new = new_stamp.split(',')
    if old == new:  # Its ctime too, which no copy keeps: the same file.
        return True
    if digest is None:
        # Restored from a backup: only its mtime and size are known.
        return old[::2] == new[::2]
    return read_digest() == digest


def follow_rewrites(fields, by_path, by_file):
    """Update the files of an ignored pair after writing their metadata.

    Args:
        fields (list[str]): The fields of the pair (see pairrecords), which
            are changed.
        by_path (dict[str, FileRewrite]): The files by their path.
        by_file (dict[tuple, FileRewrite]): By their device and inode, for a
            path that leads to the same file.

    Returns:
        bool: Whether something changed. What was not valid before writing
        the files stays so.
    """
    changed = False
    for i in range(2 if len(fields) >= 6 else 0):
        stored = FileState.from_stamp(fields[4 + i])
        rewrite = by_path.get(fields[i]) or by_file.get(stored[:2])
        if rewrite is None or not has_same_contents(
                fields[4 + i], rewrite.before.stamp,
                fields[6 + i] if len(fields) == 8 else None,
                lambda: rewrite.old_digest):
            continue
        # With other numbers, the next check also has to change the key.
        fields[4 + i] = rewrite.after._replace(
            dev=stored.dev, inode=stored.inode).stamp
        if len(fields) == 8:
            fields[6 + i] = rewrite.new_digest
        changed = True
    return changed


def use_duplicate_cache(cache):
    """Tell that a DuplicateCache has opened the database."""
    global _duplicate_cache
    _duplicate_cache = weakref.ref(cache)


def forget_duplicate_cache(cache):
    """Tell that a DuplicateCache is going to close it."""
    global _duplicate_cache
    if _duplicate_cache is not None and _duplicate_cache() in (cache, None):
        _duplicate_cache = None


@contextmanager
def _ignored_pairs(write=False):
    """Yield a transaction and the table of the ignored pairs, or None twice."""
    import lmdb
    from . import constants
    cache = _duplicate_cache() if _duplicate_cache is not None else None
    if cache is not None:
        with cache.ignored_pairs_transaction(write) as transaction:
            yield transaction
        return
    path = constants.DUPLICATE_CACHE_PATH
    if not os.path.exists(os.path.join(path, "data.mdb")):
        yield None, None
        return
    with _open_lock, lmdb.open(path, map_size=_MAP_SIZE, max_dbs=5,
                               readonly=not write, create=False) as env:
        try:
            pairs_db = env.open_db(constants.DUPLICATE_EXCEPTIONS_DB_NAME,
                                   create=False)
        except lmdb.NotFoundError:
            yield None, None
            return
        with env.begin(write=write) as txn:
            yield txn, pairs_db


def ignored_pairs_of(path, state):
    """Return the ignored pairs of a file whose metadata will be written.

    Args:
        path (str): Its path.
        state (FileState): Its state.

    Returns:
        dict[bytes, bytes]: Their records by their key, for
        keep_ignored_pairs. It is empty too when they cannot be read, which
        does not prevent writing the file.
    """
    import lmdb
    marks = (os.fsencode(os.path.abspath(path)),
             f"|{state.dev},{state.inode},".encode("ascii"))
    try:
        with _ignored_pairs() as (txn, pairs_db):
            if txn is None:
                return {}
            return {bytes(key): bytes(value)
                    for key, value in txn.cursor(db=pairs_db)
                    if marks[0] in value or marks[1] in value}
    except (lmdb.Error, OSError):
        logger.warning("Could not read the ignored pairs of %s", path, exc_info=True)
        return {}


def keep_ignored_pairs(rewrite, pairs):
    """Keep the ignored pairs of a file whose metadata was written.

    Args:
        rewrite (FileRewrite): The file.
        pairs (dict[bytes, bytes]): Its pairs (see ignored_pairs_of).
    """
    import lmdb
    by_path = {os.path.abspath(rewrite.path): rewrite}
    by_file = {rewrite.before[:2]: rewrite}
    try:
        with _ignored_pairs(write=True) as (txn, pairs_db):
            if txn is None:
                return
            for key, value in pairs.items():
                # A search for duplicates that saw the new contents may have
                # deleted it just now.
                value = txn.get(key, db=pairs_db) or value
                fields = split_pair(bytes(value).decode("utf-8", "surrogateescape"))
                if follow_rewrites(fields, by_path, by_file):
                    txn.put(key, join_pair(fields).encode("utf-8", "surrogateescape"),
                            db=pairs_db)
    except (lmdb.Error, OSError):
        logger.warning("Could not keep the ignored pairs of %s", rewrite.path,
                       exc_info=True)


def keep_calculated_data(rewrites):
    """Keep what was calculated from the pixels of the images just written.

    Without it, the next search for duplicates compares them again with all the
    others, and their similarity vectors are calculated again. Their ignored
    pairs were already kept, one file at a time (see keep_ignored_pairs).

    Args:
        rewrites (list[FileRewrite]): The images.
    """
    import sqlite3
    import lmdb
    from .embeddingcache import keep_rewritten_embeddings
    cache = _duplicate_cache() if _duplicate_cache is not None else None
    try:
        if cache is not None:
            cache.keep_rewritten_files(rewrites)
        keep_rewritten_embeddings(rewrites)
    except (lmdb.Error, sqlite3.Error):
        logger.warning("Could not keep what is known of %d written images",
                       len(rewrites), exc_info=True)
