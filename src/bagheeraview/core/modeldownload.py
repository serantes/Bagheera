"""Safely download and publish MediaPipe model files."""
import base64
import binascii
import fcntl
import hashlib
import hmac
import os
import tempfile
import threading
import time
import urllib.request
from functools import lru_cache

from bagheerainfo import USER_AGENT

from .utils import call_abandonable


class ModelOperationCancelled(RuntimeError):
    """A model download or validation was cancelled."""


def _response_md5(headers):
    values = (headers.get_all("x-goog-hash", []) if hasattr(headers, "get_all")
              else [headers.get("x-goog-hash", "")])
    hashes = [part.strip()[4:] for value in values for part in value.split(",")
              if part.strip().startswith("md5=")]
    if not hashes and headers.get("Content-MD5"):
        hashes = [headers.get("Content-MD5")]
    if not hashes:
        return None
    if len(hashes) != 1:
        raise ValueError("Model download has an ambiguous MD5 checksum")
    try:
        digest = base64.b64decode(hashes[0], validate=True)
    except (binascii.Error, ValueError) as error:
        raise ValueError("Invalid model download checksum") from error
    if len(digest) != 16:
        raise ValueError("Invalid model download checksum")
    return digest


def _file_stamp(stat):
    return (stat.st_dev, stat.st_ino, stat.st_size,
            stat.st_mtime_ns, stat.st_ctime_ns)


@lru_cache(maxsize=32)
def _model_is_valid(path, stamp, expected_sha256):
    try:
        with open(path, "rb") as file:
            if _file_stamp(os.fstat(file.fileno())) != stamp:
                return False
            header = file.read(8)
            if len(header) != 8 or header[4:8] != b"TFL3":
                return False
            file.seek(0)
            checksum = hashlib.file_digest(file, "sha256").hexdigest()
            if _file_stamp(os.fstat(file.fileno())) != stamp:
                return False
        if _file_stamp(os.stat(path)) != stamp:
            return False
    except FileNotFoundError:
        return False
    return hmac.compare_digest(checksum, expected_sha256)


def model_is_valid(path, expected_sha256):
    """Validate a pinned model, caching the result until its file stamp changes."""
    try:
        stamp = _file_stamp(os.stat(path))
    except FileNotFoundError:
        return False
    return _model_is_valid(os.fspath(path), stamp, expected_sha256)


def model_is_valid_cancellable(path, expected_sha256, should_stop):
    """Validate without retaining the caller's lock or thread on cancellation."""
    if should_stop is None:
        return model_is_valid(path, expected_sha256)
    completed, valid = call_abandonable(
        lambda _stopped, _progress: model_is_valid(path, expected_sha256),
        should_stop, name="ModelValidation")
    if not completed or should_stop():
        raise ModelOperationCancelled("Model validation cancelled")
    return valid


def _read_model_response(url, stopped, progress, acknowledged):
    """Read the network response without touching the model file or its lock."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=30) as response:
        length = response.headers.get("Content-Length")
        expected = int(length) if length is not None else None
        expected_hash = _response_md5(response.headers)
        while not stopped():
            chunk = response.read(64 * 1024)
            if not chunk:
                return expected, expected_hash
            if stopped():
                return None
            progress(chunk)
            while not stopped() and not acknowledged.wait(0.1):
                pass
            acknowledged.clear()
    return None


def download_model(url, destination, expected_sha256, should_stop=lambda: False,
                   only_if_missing=False):
    """Download a model to a temporary file and publish it atomically."""
    directory = os.path.dirname(os.path.abspath(destination))
    os.makedirs(directory, exist_ok=True)
    with open(destination + ".lock", "a+b") as lock:
        while True:
            if should_stop():
                raise ModelOperationCancelled("Download cancelled")
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                time.sleep(0.1)
        if only_if_missing and model_is_valid_cancellable(
                destination, expected_sha256, should_stop):
            return
        fd, temporary = tempfile.mkstemp(prefix=".model-", dir=directory)
        try:
            with os.fdopen(fd, "wb") as output:
                checksum = hashlib.md5(usedforsecurity=False)
                size = 0
                acknowledged = threading.Event()

                def write_chunk(chunk):
                    nonlocal size
                    output.write(chunk)
                    checksum.update(chunk)
                    size += len(chunk)
                    acknowledged.set()

                completed, response_info = call_abandonable(
                    lambda stopped, progress: _read_model_response(
                        url, stopped, progress, acknowledged),
                    should_stop, write_chunk, name="ModelDownload")
                if not completed:
                    raise ModelOperationCancelled("Download cancelled")
                expected, expected_hash = response_info
            if should_stop():
                raise ModelOperationCancelled("Download cancelled")
            if expected is not None and size != expected:
                raise IOError(f"Incomplete model download: {size} of {expected} bytes")
            if expected_hash is not None and not hmac.compare_digest(
                    checksum.digest(), expected_hash):
                raise IOError("Model download checksum mismatch")
            if not model_is_valid_cancellable(temporary, expected_sha256, should_stop):
                raise ValueError("Downloaded model has an invalid SHA-256 or TFLite header")
            if should_stop():
                raise ModelOperationCancelled("Download cancelled")
            os.replace(temporary, destination)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
