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

See also:
    duplicatecache.DuplicateCache.keep_rewritten_files and
    embeddingcache.keep_rewritten_embeddings, which use them.
"""
import hashlib
from typing import NamedTuple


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
