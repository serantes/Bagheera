"""The thumbnails of the desktop, shared with Dolphin and other programs.

They follow the Thumbnail Managing Standard of freedesktop.org: PNG images in
a folder of the cache for each size, named after the address of the file, with
that address and the modification time of the file inside.
"""
import glob
import hashlib
import logging
import os
import stat

from PySide6.QtCore import QMimeDatabase, QSize, QStorageInfo, Qt, QUrl
from PySide6.QtGui import QImage, QImageReader

logger = logging.getLogger(__name__)


def _cache_folder():
    base = os.environ.get("XDG_CACHE_HOME", "")
    if not os.path.isabs(base):
        base = os.path.expanduser("~/.cache")
    return os.path.join(base, "thumbnails")


CACHE_FOLDER = _cache_folder()
# From the smallest one: any of them is larger than the icons of the table.
_SIZES = ("normal", "large", "x-large", "xx-large")
_NORMAL = QSize(128, 128)


def load_thumbnail(path, size):
    """Return the thumbnail of a file.

    It is the one of the cache, which other programs also make for videos and
    documents. That of an image is made, and kept there, when it is missing.

    Args:
        path (str): The file.
        size (QSize): The space it has to fit in.

    Returns:
        QImage: The thumbnail; a null image when there is none.
    """
    # As KDE does: the name comes from the file, not from a link to it, but the
    # links among its folders are left.
    if os.path.islink(path):
        path = os.path.realpath(path)
    try:
        info = os.stat(path)
    except OSError:
        return QImage()
    if not stat.S_ISREG(info.st_mode):
        return QImage()
    address = bytes(QUrl.fromLocalFile(path).toEncoded()).decode("ascii")
    name = hashlib.md5(address.encode(), usedforsecurity=False).hexdigest() + ".png"
    modified = str(info.st_mtime_ns // 10**9)

    image = _read(name, address, modified)
    if image.isNull():
        image = _make(path)
        if not image.isNull() and _may_be_kept(path, info.st_dev):
            _keep(image, name, address, modified)
    if image.isNull():
        return image
    return image.scaled(size, Qt.KeepAspectRatio, Qt.SmoothTransformation)


def _read(name, address, modified):
    """Return the thumbnail of the cache, or a null image if the file has
    changed since it was made."""
    for size in _SIZES:
        path = os.path.join(CACHE_FOLDER, size, name)
        if not os.path.exists(path):
            continue
        # A reader and not QImage(path), which does not let Python go on.
        image = QImageReader(path).read()
        if image.text("Thumb::URI") == address and \
                image.text("Thumb::MTime") == modified:
            return image
    return QImage()


def _make(path):
    """Return the thumbnail of an image, not larger than the normal size."""
    if not QMimeDatabase().mimeTypeForFile(path).name().startswith("image/"):
        return QImage()
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    source = reader.size()
    if source.isValid() and source.boundedTo(_NORMAL) != source:
        # Decoded at that size instead of the full one.
        reader.setScaledSize(source.scaled(_NORMAL, Qt.KeepAspectRatio))
    image = reader.read()
    if not image.isNull() and image.size().boundedTo(_NORMAL) != image.size():
        image = image.scaled(_NORMAL, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return image


def _keep(image, name, address, modified):
    """Add a thumbnail to the cache."""
    import tempfile  # Here: see bagheerainfo.core.files.replace_file.
    image = image.convertToFormat(
        QImage.Format_ARGB32 if image.hasAlphaChannel() else QImage.Format_RGB32)
    # Only the pixels: the texts of the source may be long, or private.
    kept = QImage(image.constBits(), image.width(), image.height(),
                  image.bytesPerLine(), image.format()).copy()
    kept.setColorSpace(image.colorSpace())
    kept.setText("Thumb::URI", address)
    kept.setText("Thumb::MTime", modified)
    kept.setText("Software", "Bagheera Search")
    folder = os.path.join(CACHE_FOLDER, _SIZES[0])
    try:
        for directory in (CACHE_FOLDER, folder):
            os.makedirs(directory, mode=0o700, exist_ok=True)
        # Another program may be reading it, or making it too. Not with
        # replace_file: it changes the umask, which the threads share.
        handle, temporary = tempfile.mkstemp(dir=folder, prefix=".", suffix=".png")
        os.close(handle)
        try:
            if kept.save(temporary, "PNG"):
                os.replace(temporary, os.path.join(folder, name))
                temporary = None
        finally:
            if temporary is not None:
                os.unlink(temporary)
    except OSError:
        logger.debug("Could not keep the thumbnail of %s", address, exc_info=True)


def _may_be_kept(path, device):
    """Whether the thumbnail of a file may be added to the cache.

    Those of an encrypted volume would be readable once it is closed. The
    standard also leaves out the thumbnails themselves.
    """
    path = os.path.realpath(path)
    if path.startswith(os.path.join(os.path.realpath(CACHE_FOLDER), "")):
        return False
    try:
        if os.stat(os.path.dirname(CACHE_FOLDER)).st_dev == device:
            return True
    except OSError:
        return False
    return not _is_encrypted(QStorageInfo(path))


def _is_encrypted(volume):
    """Whether a volume is encrypted, or may be."""
    if not volume.isValid():
        return True
    kind = bytes(volume.fileSystemType()).decode(errors="replace")
    # Those of Plasma Vault (CryFS, gocryptfs, EncFS) are among the first.
    if kind.startswith("fuse.") or kind in ("fuse", "ecryptfs"):
        return True
    try:
        number = os.stat(bytes(volume.device())).st_rdev
    except OSError:
        return False  # Of the network.
    # A volume may be made of others: LVM on an encrypted partition.
    devices = [f"/sys/dev/block/{os.major(number)}:{os.minor(number)}"]
    while devices:
        device = devices.pop()
        try:
            with open(f"{device}/dm/uuid", encoding="ascii") as file:
                if file.read().startswith("CRYPT-"):
                    return True
        except OSError:
            pass  # Not made by the device mapper.
        devices += glob.glob(f"{device}/slaves/*")
    return False
