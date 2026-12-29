"""
The records of the pairs of images of the duplicate cache.

A pair is stored as text, with its fields separated by "|". The pairs pending
review and those that the user ignored only share the first four:

    path 1|path 2|similarity|time|method|AI similarity
    path 1|path 2|similarity|time|stamp 1|stamp 2|digest 1|digest 2

Earlier versions wrote only some of them. The separator is also valid in a
path, but not in the fields that follow, so a record is read from its end.

The key of a pair has the device and the inode of both files. A disk that is
connected later may get the device of one that is not there any more, and then
some of its files have the numbers of others.

Functions:
    split_pair: Return the fields of a record.
    join_pair: Return the record of some fields.
    have_same_files: Return whether two records are about the same files.
    detached_key: Return the key of a pair whose own key is not free.
    store_ignored_pair: Store an ignored pair without losing another one.
"""
import hashlib
import os
import re

_STAMP = r"\|\d+,\d+,-?\d+,-?\d+,\d+"
# What follows the paths. The slash, which every path has and no field does,
# keeps the end of a path from being taken for a field.
_FIELDS = re.compile(
    r"\|[^|/]*\|[^|/]*"
    r"(?:\|[a-z]+\|[^|/]*|(?:" + _STAMP + r"){2}(?:(?:\|[0-9a-f]{64}){2})?)?\Z")


def split_pair(text):
    """Return the fields of a record.

    Args:
        text (str): The record.

    Returns:
        list[str]: The two paths and the fields that follow them. It is empty
        when the paths are not known: the first versions did not store them,
        and those before join_pair wrote records that can be read in several
        ways when the name of a folder ends with the separator.
    """
    match = _FIELDS.search(text)
    paths = text[:match.start()] if match else text
    if paths.count("|") == 1:
        first, second = paths.split("|")
    elif "|//" in paths:  # See join_pair.
        first, second = paths.split("|//", 1)
        second = "/" + second
    elif paths.count("|/") == 1:
        # Both paths are absolute: the second one starts there.
        first, second = paths.split("|/")
        second = "/" + second
    else:
        return []
    return [first, second, *(match[0].split("|")[1:] if match else ())]


def join_pair(fields):
    """Return the record of some fields.

    Args:
        fields (Iterable): The two paths, absolute and normalized, and the
            fields that follow them.

    Returns:
        str: The record.
    """
    first, second, *others = map(str, fields)
    if "|/" in first or "|/" in second:
        # The name of a folder ends with the separator, so it would not be
        # known where the second path starts. Two slashes tell it: a path does
        # not have them, and they lead to the same file.
        second = "/" + second
    return "|".join((first, second, *others))


def have_same_files(fields, others):
    """Return whether two records with the same key are about the same files.

    Args:
        fields (list[str]): The fields of a record (see split_pair).
        others (list[str]): Those of the other one.

    Returns:
        bool: False too when it is not known.
    """
    if set(fields[:2]) == set(others[:2]):
        return True

    def contents(record):
        # Not the ctime, which changes when a file is moved.
        stamps = (stamp.split(",") for stamp in record[4:6])
        return sorted((dev, inode, mtime, size)
                      for dev, inode, mtime, _ctime, size in stamps)

    return contents(fields) == contents(others) != []


def detached_key(paths):
    """Return the key of a pair whose own key belongs to other files now.

    It is made from the paths and the device 0, which no file has. The pair
    gets its own key back when its files are found again.

    Args:
        paths (Iterable[str]): The paths of the pair.

    Returns:
        bytes: The key.
    """
    return "-".join(sorted(
        "0-" + hashlib.sha256(os.fsencode(path)).hexdigest()[:16]
        for path in paths)).encode("ascii")


def store_ignored_pair(txn, db, key, value):
    """Store an ignored pair without losing another one with the same key.

    The other one is about the files of a disk that is not connected. It is
    kept with a key of its own (see detached_key).

    Args:
        txn (lmdb.Transaction): Write transaction.
        db (lmdb._Database): The database of the ignored pairs.
        key (bytes): The key of the pair.
        value (bytes): Its record.
    """
    stored = txn.get(key, db=db)
    if stored is not None:
        others = split_pair(stored.decode("utf-8", "surrogateescape"))
        fields = split_pair(value.decode("utf-8", "surrogateescape"))
        if others and not have_same_files(fields, others):
            txn.put(detached_key(others[:2]), stored, db=db)
    txn.put(key, value, db=db)
