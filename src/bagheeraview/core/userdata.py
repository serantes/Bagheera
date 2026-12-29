"""
What the user adds in Bagheera Image Viewer, for the backups of the suite.

The thumbnails, the hashes and the vectors are made again by reading the
images, and the tags, ratings and regions are in the images themselves. The
rest would be lost: the bookmarks, the layouts, the pairs marked as not
being duplicates, the reference faces (which face is whose, learned when the
user names them), the history and the settings. This module writes them as
text, and puts them back (see bagheerainfo.core.backup). It does the same
with the plugins of the information cards (see bagheerainfo.core.plugins).

The ignored pairs are written by the paths of their files, without hashes
nor inodes: those of the current files are looked for when they are put
back.

Other applications of the suite may be running: the databases allow it, but
the viewer replaces the settings and the history when it closes.

Classes:
    Collected: What the user added, for a backup.

Functions:
    collect: Return what the user added.
    parts_of: Return which parts a backup has.
    restore: Put back some parts of a backup.
"""
import errno
import json
import logging
import os
import struct
import time
from dataclasses import dataclass, field

import lmdb

from bagheerainfo.core import plugins
from bagheerainfo.core.backup import (
    ADDED, FAILED, REMOVED, TEXT, TEXTS, UNCHANGED, Result, change_status,
    check_record, is_text, json_text)
from bagheerainfo.core.files import replace_file

from . import constants, personrecognition
from .bookmarks import folder_path, is_folder_record
from .pairrecords import (
    have_same_files, join_pair, split_pair, store_ignored_pair)
from .utils import call_abandonable

logger = logging.getLogger(__name__)

#: The parts of a backup, in the order they are restored: looking for the
#: files of the pairs may take long, and can be stopped.
PARTS = ("bookmarks", "layouts", "history", "settings", "plugins", "faces",
         "pairs")

#: Results of each part (Result.section).
SECTIONS = {"bookmarks": "bookmark", "layouts": "layout",
            "history": "history", "settings": "settings",
            "plugins": "plugin", "faces": "face", "pairs": "pair"}

_BOOKMARKS = "bookmarks.json"
_HISTORY = "history.json"
_FACES = "reference_faces.json"
_PAIRS = "ignored_pairs.json"
_LAYOUTS_DIR = "layouts"
_SETTINGS_DIR = "settings"
_PLUGINS_DIR = "plugins"
_LAYOUT_SUFFIX = ".layout"
_FILES = {"bookmarks": _BOOKMARKS, "history": _HISTORY, "faces": _FACES,
          "pairs": _PAIRS}

# The settings of each application; those of Bagheera Manager only have the
# dismissed problems, kept apart, and the state of its window.
_SETTINGS_FILES = ("bagheeraviewrc", "bagheeraguirc", "bagheeratagsrc",
                   "config.json")
# This one is not JSON.
_INI_FILES = ("bagheeratagsrc",)

_PAIR_FIELDS = {"files": TEXTS}
_FACE_FIELDS = {"id": TEXT, "tag": TEXT}
# As in duplicatecache: an environment has the same size in every program.
_PAIRS_MAP_SIZE = 50 * 1024 * 1024 * 1024


@dataclass
class Collected:
    """What the user added, for a backup.

    Attributes:
        files (dict[str, str | bytes]): The files, by their path in the
            backup.
        executables (set[str]): Which of them can be run.
        counts (dict[str, int]): How many records each part has.
        unreadable (list[str]): The files that are damaged, left out.
        left_out (list[str]): The files of the plugins that are too big or
            cannot be read, left out too.
        lost_pairs (int): How many ignored pairs do not say their files.
    """

    files: dict
    counts: dict
    executables: set = field(default_factory=set)
    unreadable: list = field(default_factory=list)
    left_out: list = field(default_factory=list)
    lost_pairs: int = 0


def _pretty(data):
    return json_text(data, indent=2) + "\n"


def _lines(records):
    """Return a JSON list with a record in each line."""
    if not records:
        return "[]\n"
    return "[\n" + ",\n".join(
        json_text(record) for record in records) + "\n]\n"


def _read_text(path):
    """Return the text of a file of the user, or None if there is not one."""
    try:
        with open(path, encoding="utf-8") as file:
            return file.read()
    except FileNotFoundError:
        return None


def _read_list(path, unreadable=None):
    """Return the list of a JSON file of the user.

    Args:
        path (str): The file.
        unreadable (list[str] | None): Where its path is added when what it
            has is not a list; it is then taken as empty, as the viewer does.

    Raises:
        OSError: The file cannot be read.
    """
    try:
        text = _read_text(path)
        data = [] if text is None else json.loads(text)
        if isinstance(data, list):
            return data
    except (ValueError, RecursionError):
        pass
    logger.warning("%s is not a list", path)
    if unreadable is not None:
        unreadable.append(path)
    return []


def _write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with replace_file(path) as file:
        file.write(text)


def _layouts():
    """Return the names of the files of the layouts saved."""
    try:
        names = os.listdir(constants.LAYOUTS_DIR)
    except FileNotFoundError:
        return []
    return sorted(name for name in names if name.endswith(_LAYOUT_SUFFIX))


def _faces():
    """Return the records of the reference faces."""
    if not os.path.isdir(personrecognition.PERSON_RECOGNITION_PATH):
        return []  # Opening it would create it.
    return personrecognition.PersonRecognitionDB.get_instance().get_all_faces()


def _open_pairs(create=False):
    """Open the ignored pairs; return the environment and the database.

    Returns:
        tuple: Both, or (None, None) when there are none and they are not
        created.
    """
    path = constants.DUPLICATE_CACHE_PATH
    if not os.path.isfile(os.path.join(path, "data.mdb")):
        if not create:
            return None, None
        os.makedirs(path, exist_ok=True)
    options = ({"map_size": _PAIRS_MAP_SIZE, "create": True} if create
               else {"readonly": True, "create": False})
    env = lmdb.open(path, max_dbs=5, **options)
    try:
        return env, env.open_db(constants.DUPLICATE_EXCEPTIONS_DB_NAME,
                                create=create)
    except lmdb.NotFoundError:
        env.close()
        return None, None


def _read_pairs(env, pairs_db):
    """Return the ignored pairs: key to its fields (see split_pair)."""
    pairs = {}
    with env.begin(db=pairs_db) as txn:
        for key, value in txn.cursor():
            pairs[bytes(key)] = split_pair(
                bytes(value).decode("utf-8", "surrogateescape"))
    return pairs


def _pair_record(fields):
    """Return the record of a pair, or None if it does not say its files."""
    # path 1, path 2, similarity, time and, for each file, its state and the
    # digest of its contents (see DuplicateCache.mark_as_exception).
    if len(fields) not in (4, 6, 8):
        return None
    record = {"files": fields[:2]}
    if len(fields) > 4:
        record["sizes"] = [int(state.split(",")[4]) for state in fields[4:6]]
    if fields[2]:
        record["similarity"] = float(fields[2])
    record["time"] = int(float(fields[3] or 0))
    return record


def _collect_pairs():
    env, pairs_db = _open_pairs()
    if env is None:
        return [], 0
    try:
        pairs = _read_pairs(env, pairs_db)
    finally:
        env.close()
    records = []
    lost = 0
    for fields in pairs.values():
        try:
            record = _pair_record(fields)
        except (ValueError, IndexError):
            record = None
        if record is None:
            lost += 1
        else:
            records.append(record)
    return sorted(records, key=lambda record: record["files"]), lost


def collect():
    """Return what the user added, as the files of a backup.

    Returns:
        Collected: The files and what is known of them.

    Raises:
        OSError, lmdb.Error: Something could not be read; a backup without
            it would look complete.
    """
    unreadable = []
    bookmarks = _read_list(constants.BOOKMARKS_PATH, unreadable)
    history = _read_list(constants.HISTORY_PATH, unreadable)
    faces = [{"id": record["face_id"],
              **{key: value for key, value in record.items()
                 if key != "face_id"}} for record in _faces()]
    faces.sort(key=lambda record: (str(record.get("tag")), record["id"]))
    pairs, lost = _collect_pairs()
    files = {_BOOKMARKS: _pretty(bookmarks), _HISTORY: _lines(history),
             _FACES: _lines(faces), _PAIRS: _lines(pairs)}
    counts = {"bookmarks": len(bookmarks), "layouts": 0,
              "history": len(history), "settings": 0, "faces": len(faces),
              "pairs": len(pairs)}
    for part, folder, source, names in (
            ("layouts", _LAYOUTS_DIR, constants.LAYOUTS_DIR, _layouts()),
            ("settings", _SETTINGS_DIR, constants.CONFIG_DIR, _SETTINGS_FILES)):
        for name in names:
            path = os.path.join(source, name)
            try:
                text = _read_text(path)
            except UnicodeDecodeError:
                unreadable.append(path)
                continue
            if text is not None:
                files[f"{folder}/{name}"] = text
                counts[part] += 1
    contents, executables, left_out = plugins.read_files()
    files.update((f"{_PLUGINS_DIR}/{name}", content)
                 for name, content in contents.items())
    counts["plugins"] = len(contents)
    return Collected(
        files, counts, {f"{_PLUGINS_DIR}/{name}" for name in executables},
        unreadable, left_out, lost)


def parts_of(backup):
    """Return the parts that a backup has, with their number of records."""
    counts = {part: len(backup.lists[name]) for part, name in _FILES.items()
              if name in backup.lists}
    for part, folder in (("layouts", _LAYOUTS_DIR),
                         ("settings", _SETTINGS_DIR),
                         ("plugins", _PLUGINS_DIR)):
        count = len(backup.folder(folder))
        if count:
            counts[part] = count
    return counts


def _restore_bookmarks(backup, remove_others, _should_stop):
    """Put back the bookmarks; those of the backup go first."""
    def identity(bookmark):
        # The one of a folder has no query.
        return (bookmark.get("query"), bookmark.get("comment") or "",
                folder_path(bookmark))

    def name_of(bookmark):
        query, comment, folder = identity(bookmark)
        return str(comment or query or "/".join(folder or ()))

    current = [bookmark for bookmark in _read_list(constants.BOOKMARKS_PATH)
               if isinstance(bookmark, dict)]
    before = {identity(bookmark): bookmark for bookmark in current}
    results = []
    kept = {}
    for bookmark in backup.lists[_BOOKMARKS]:
        if not isinstance(bookmark, dict):
            results.append(Result("bookmark", "", FAILED, [("not_record", "")]))
            continue
        invalid = None
        if folder_path(bookmark) is None:
            invalid = "folder"
        elif not is_folder_record(bookmark) and (
                not is_text(bookmark.get("query")) or any(
                    not isinstance(bookmark.get(key, ""), str)
                    for key in ("comment", "shortcut"))):
            invalid = "query"
        elif is_folder_record(bookmark) and not folder_path(bookmark):
            invalid = "folder"
        if invalid:
            results.append(Result("bookmark", name_of(bookmark), FAILED,
                                  [("invalid_field", invalid)]))
            continue
        key = identity(bookmark)
        if key in kept:
            results.append(Result("bookmark", name_of(bookmark), FAILED,
                                  [("repeated", key[0] or name_of(bookmark))]))
            continue
        kept[key] = bookmark
    others = [bookmark for bookmark in current if identity(bookmark) not in kept]
    for key, bookmark in kept.items():
        old = before.get(key)
        if old is None and not is_folder_record(bookmark):
            # One moved to another folder since then goes back to its own.
            old = next((other for other in others
                        if identity(other)[:2] == key[:2]), None)
            if old is not None:
                others.remove(old)
        results.append(Result("bookmark", name_of(bookmark),
                              change_status(old, bookmark)))
    if remove_others:
        results += [Result("bookmark", name_of(bookmark), REMOVED)
                    for bookmark in others]
        others = []
    _write_text(constants.BOOKMARKS_PATH,
                json.dumps([*kept.values(), *others], indent=4))
    return results


def _restore_history(backup, remove_others, _should_stop):
    """Put back the history; each entry keeps its latest date."""
    current = {entry["path"]: entry
               for entry in _read_list(constants.HISTORY_PATH)
               if isinstance(entry, dict) and is_text(entry.get("path"))}
    entries = {} if remove_others else dict(current)
    results = []
    found = set()
    for entry in backup.lists[_HISTORY]:
        if not isinstance(entry, dict) or not all(
                is_text(entry.get(key)) for key in ("path", "date")):
            results.append(Result("history", "", FAILED, [("not_record", "")]))
            continue
        path = entry["path"]
        if path in found:
            results.append(Result("history", path, FAILED, [("repeated", path)]))
            continue
        found.add(path)
        other = entries.get(path)
        if other is None or str(other.get("date")) < entry["date"]:
            entries[path] = entry
        results.append(Result("history", path, change_status(
            current.get(path), entries[path])))
    if remove_others:
        results += [Result("history", path, REMOVED)
                    for path in current if path not in found]
    _write_text(constants.HISTORY_PATH, json.dumps(sorted(
        entries.values(), key=lambda entry: str(entry.get("date")),
        reverse=True), indent=4))
    return results


def _restore_file(section, name, path, text, is_json):
    """Put back a whole file of the user."""
    if text is None:
        return Result(section, name, FAILED, [("unreadable_text", "")])
    if is_json:
        try:
            valid = isinstance(json.loads(text), dict)
            detail = ""
        except (ValueError, RecursionError) as error:
            valid, detail = False, str(error)
        if not valid:
            return Result(section, name, FAILED, [("bad_json", detail)])
    try:
        try:
            before = _read_text(path)
        except UnicodeDecodeError:  # Damaged: it is replaced.
            before = ""
        status = change_status(before, text)
        if status != UNCHANGED:
            _write_text(path, text)
    except (OSError, ValueError) as error:
        return Result(section, name, FAILED, [("store_error", str(error))])
    return Result(section, name, status)


def _restore_layouts(backup, remove_others, _should_stop):
    results = []
    names = set()
    for path in backup.folder(_LAYOUTS_DIR):
        name = path.rpartition("/")[2]
        if not name.endswith(_LAYOUT_SUFFIX):
            continue  # A copy left by an editor.
        names.add(name)
        results.append(_restore_file(
            "layout", name.removesuffix(_LAYOUT_SUFFIX),
            os.path.join(constants.LAYOUTS_DIR, name), backup.text(path), True))
    if remove_others:
        for name in _layouts():
            if name not in names:
                os.unlink(os.path.join(constants.LAYOUTS_DIR, name))
                results.append(Result(
                    "layout", name.removesuffix(_LAYOUT_SUFFIX), REMOVED))
    return results


def _restore_settings(backup, _remove_others, _should_stop):
    """Put back the files of settings; each one is replaced whole."""
    return [_restore_file("settings", name,
                          os.path.join(constants.CONFIG_DIR, name),
                          backup.text(f"{_SETTINGS_DIR}/{name}"),
                          name not in _INI_FILES)
            for name in _SETTINGS_FILES
            if f"{_SETTINGS_DIR}/{name}" in backup.files]


def _restore_plugins(backup, remove_others, _should_stop):
    """Put back the plugins and the files they use."""
    contents, executables, _left_out = plugins.read_files()
    results = []
    names = set()
    for path in backup.folder(_PLUGINS_DIR):
        name = path.removeprefix(f"{_PLUGINS_DIR}/")
        if plugins.is_ignored(name):
            continue  # A copy left by an editor.
        names.add(name)
        old = ((contents[name], name in executables) if name in contents
               else None)
        new = (backup.files[path], path in backup.executables)
        status = change_status(old, new)
        try:
            if status == ADDED and os.path.lexists(
                    os.path.join(plugins.PLUGINS_DIR, name)):
                # The backup made before this restoration does not have it.
                raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST))
            if status != UNCHANGED:
                plugins.write_file(name, *new)
        except OSError as error:
            results.append(Result("plugin", name, FAILED,
                                  [("store_error", str(error))]))
            continue
        results.append(Result("plugin", name, status))
    if remove_others:
        for name in contents:
            if name in names:
                continue
            try:
                plugins.remove_file(name)
            except OSError as error:
                results.append(Result("plugin", name, FAILED,
                                      [("store_error", str(error))]))
            else:
                results.append(Result("plugin", name, REMOVED))
    return results


def _restore_faces(backup, remove_others, _should_stop):
    """Put back the reference faces."""
    before = {record["face_id"]: record for record in _faces()}
    results = []
    kept = set()
    faces = []
    for record in backup.lists[_FACES]:
        values, notes = check_record(
            {key: record.get(key) for key in _FACE_FIELDS}
            if isinstance(record, dict) else record, _FACE_FIELDS)
        source = record.get("source") if isinstance(record, dict) else None
        path = source.get("path") if isinstance(source, dict) else None
        tag = values.get("tag", "")
        result = Result("face", f"{tag} · {path}" if path else tag, ADDED, notes)
        results.append(result)
        face_id = values.get("id")
        if face_id in kept:
            notes.append(("repeated", face_id))
        elif not notes and not tag:
            notes.append(("missing_name", ""))
        if face_id:
            kept.add(face_id)
        if notes:
            result.status = FAILED
            continue
        current = before.get(face_id)
        new = (tag, record.get("encoding"), source)
        result.status = change_status(current and (
            current["tag"], current["encoding"], current.get("source")), new)
        if result.status != UNCHANGED:
            faces.append((result, (face_id, new[1], tag, source)))
    if faces or (remove_others and before):
        database = personrecognition.PersonRecognitionDB.get_instance()
        stored = database.add_faces([face for _result, face in faces])
        for (result, _face), done in zip(faces, stored):
            if not done:
                result.status = FAILED
                result.notes.append(("invalid_field", "encoding"))
        if remove_others:
            for face_id, record in before.items():
                if face_id not in kept and database.remove_face(face_id):
                    results.append(Result("face", record["tag"], REMOVED))
    return results


def _file_states(paths, should_stop):
    """Return the os.stat result of some files, None for the missing ones.

    Returns:
        dict[str, os.stat_result | None] | None: None when stopped.
    """
    def read(stopped, _progress):
        states = {}
        for path in paths:
            if stopped():
                break
            try:
                states[path] = os.stat(path)
            except (OSError, ValueError):
                states[path] = None
        return states

    completed, states = call_abandonable(
        read, should_stop, name="BackupFileStates", wait_for_slot=True)
    return states if completed else None


def _pair_key(states):
    """Return the key of a pair (see DuplicateCache)."""
    return "-".join(sorted(
        f"{state.st_dev}-{struct.pack('Q', state.st_ino).hex()}"
        for state in states)).encode("utf-8")


def _pair_problem(record, files, states):
    """Return why a pair cannot be restored, as a note, or None."""
    for path, state in zip(files, states):
        if state is None:
            return "file_not_found", path
    sizes = record.get("sizes")
    if isinstance(sizes, list) and len(sizes) == 2:
        for path, state, size in zip(files, states, sizes):
            if state.st_size != size:
                return "file_changed", path
    return None


def _pair_fields(record, files, states):
    """Return the fields to store of a pair (see split_pair).

    They have no digest of the contents: the viewer adds them the next time it
    looks for duplicates, as with the pairs of old versions.
    """
    similarity = record.get("similarity")
    if not isinstance(similarity, (int, float)):
        similarity = ""
    elif similarity == int(similarity):
        similarity = int(similarity)
    when = record.get("time")
    when = int(when) if isinstance(when, (int, float)) else int(time.time())
    marks = [f"{state.st_dev},{state.st_ino},{state.st_mtime_ns},"
             f"{state.st_ctime_ns},{state.st_size}" for state in states]
    return [*files, similarity, when, *marks]


def _restore_pairs(backup, remove_others, should_stop):
    """Put back the pairs that are not duplicates, if their files are there."""
    results = []
    wanted = []
    for record in backup.lists[_PAIRS]:
        values, notes = check_record(
            {"files": record.get("files")} if isinstance(record, dict)
            else record, _PAIR_FIELDS)
        files = values.get("files") or []
        result = Result("pair", " | ".join(files), ADDED, notes)
        results.append(result)
        if not notes and len(files) != 2:
            notes.append(("invalid_field", "files"))
        if notes:
            result.status = FAILED
        else:
            wanted.append((result, record, files))
    states = _file_states(dict.fromkeys(
        path for _result, _record, files in wanted for path in files),
        should_stop)
    if states is None:
        for result, _record, _files in wanted:
            result.status = FAILED
            result.notes.append(("cancelled", ""))
        return results
    env, pairs_db = _open_pairs(create=True)
    try:
        before = _read_pairs(env, pairs_db)
        in_backup = {frozenset(files) for _result, _record, files in wanted}
        kept = set()
        with env.begin(write=True, db=pairs_db) as txn:
            for result, record, files in wanted:
                found = [states[path] for path in files]
                problem = _pair_problem(record, files, found)
                if problem is not None:
                    result.status = FAILED
                    result.notes.append(problem)
                    continue
                key = _pair_key(found)
                fields = _pair_fields(record, files, found)
                kept.add(key)
                if key in before and (not before[key] or
                                      have_same_files(before[key], fields)):
                    result.status = UNCHANGED  # Its digests are kept too.
                else:
                    store_ignored_pair(txn, pairs_db, key,
                                       join_pair(fields).encode("utf-8"))
            if remove_others:
                for key, fields in before.items():
                    # Those whose files are not known are not in any backup.
                    if fields and key not in kept and \
                            frozenset(fields[:2]) not in in_backup:
                        txn.delete(key)
                        results.append(Result(
                            "pair", " | ".join(fields[:2]), REMOVED))
    finally:
        env.close()
    return results


_RESTORERS = {"bookmarks": _restore_bookmarks, "layouts": _restore_layouts,
              "history": _restore_history, "settings": _restore_settings,
              "plugins": _restore_plugins, "faces": _restore_faces,
              "pairs": _restore_pairs}


def restore(backup, parts, remove_others=False, should_stop=lambda: False):
    """Put back some parts of a backup.

    A part that fails does not stop the others.

    Args:
        backup (bagheerainfo.core.backup.Backup): The backup.
        parts (Collection[str]): The parts (see PARTS) wanted.
        remove_others (bool): Remove what the backup does not have.
        should_stop (Callable[[], bool]): Whether to stop looking for the
            files of the ignored pairs.

    Returns:
        list[Result]: What was done with each record.
    """
    results = []
    available = parts_of(backup)
    for part in PARTS:
        if part not in parts or part not in available:
            continue
        try:
            results += _RESTORERS[part](backup, remove_others, should_stop)
        except (OSError, ValueError, lmdb.Error) as error:
            logger.warning("Could not restore %s", part, exc_info=True)
            results.append(Result(SECTIONS[part], "", FAILED,
                                  [("store_error", str(error))]))
    return results
