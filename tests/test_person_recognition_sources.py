"""The reference faces follow the images renamed, moved or deleted."""
import os

import pytest

from bagheeraview.core import personrecognition
from bagheeraview.core.personrecognition import (
    PersonRecognitionDB, relocate_face_sources, remove_face_sources,
    stored_person_recognition_db)

REGION = {"x": 0.5, "y": 0.5, "w": 0.4, "h": 0.4}
# A second face of the same image: a face added on the region of another
# face of the same image replaces it (see PersonRecognitionDB.add_face).
OTHER_REGION = {"x": 0.15, "y": 0.15, "w": 0.2, "h": 0.2}


def _encoding(seed):
    return [((seed * 7 + i) % 13) / 13.0 for i in range(128)]


def _add(db, face_id, path, tag="Person/Ana", seed=1, region=REGION):
    assert db.add_face(face_id, _encoding(seed), tag,
                       source={"path": path, **region})


@pytest.fixture
def db(tmp_path):
    database = PersonRecognitionDB(db_path=str(tmp_path / "db"))
    try:
        yield database
    finally:
        database.close()


def _reopened(db):
    """Return the records as stored on disk, read by a fresh instance."""
    path = db.db_path
    db.close()
    fresh = PersonRecognitionDB(db_path=path)
    try:
        return fresh.source_paths()
    finally:
        fresh.close()


@pytest.mark.parametrize("cache_loaded", [False, True])
def test_relocate_sources_moves_the_faces_of_an_image(db, tmp_path, cache_loaded):
    old = str(tmp_path / "old" / "a.jpg")
    new = str(tmp_path / "new" / "a.jpg")
    other = str(tmp_path / "old" / "b.jpg")
    _add(db, "face_a1", old, seed=1)
    _add(db, "face_a2", old, seed=2, region=OTHER_REGION)
    _add(db, "face_b", other, seed=3)
    db.close()
    if cache_loaded:
        db.count()

    assert db.relocate_sources({old: new}) == 2

    expected = {"face_a1": new, "face_a2": new, "face_b": other}
    assert db.source_paths() == expected
    assert _reopened(db) == expected


def test_relocate_sources_keeps_encodings_and_tags(db, tmp_path):
    old = str(tmp_path / "a.jpg")
    new = str(tmp_path / "renamed.jpg")
    _add(db, "face_a", old, tag="Person/Ana", seed=4)

    db.relocate_sources({old: new})

    tag, face_id = db.identify_person(_encoding(4))
    assert (tag, face_id) == ("Person/Ana", "face_a")
    # The face is still found from its new image.
    assert db.remove_face_by_source(new, REGION) == 1


def test_relocate_sources_with_non_ascii_paths(db, tmp_path):
    old = str(tmp_path / "日本" / "山田はなこ.jpg")
    new = str(tmp_path / "Japan" / "Yamada Hanako.jpg")
    _add(db, "face_jp", old)
    db.close()  # Matched against the raw stored records.

    assert db.relocate_sources({old: new}) == 1
    assert db.source_paths() == {"face_jp": new}


def test_relocate_sources_deletes_the_faces_of_a_replaced_image(db, tmp_path):
    moved = str(tmp_path / "a.jpg")
    replaced = str(tmp_path / "b.jpg")
    _add(db, "face_a", moved, seed=1)
    _add(db, "face_b", replaced, seed=2)

    # "a.jpg" is moved over "b.jpg": the faces of the old "b.jpg" are gone.
    assert db.relocate_sources({moved: replaced}) == 1

    assert db.source_paths() == {"face_a": replaced}
    tag, face_id = db.identify_person(_encoding(2), tolerance=0)
    assert (tag, face_id) == (None, None)


def test_relocate_sources_swapping_two_images_keeps_both(db, tmp_path):
    first = str(tmp_path / "1.jpg")
    second = str(tmp_path / "2.jpg")
    _add(db, "face_1", first, seed=1)
    _add(db, "face_2", second, seed=2)

    assert db.relocate_sources({first: second, second: first}) == 2

    assert db.source_paths() == {"face_1": second, "face_2": first}


def test_relocate_sources_ignores_unknown_and_identical_paths(db, tmp_path):
    path = str(tmp_path / "a.jpg")
    _add(db, "face_a", path)

    assert db.relocate_sources({}) == 0
    assert db.relocate_sources({path: path}) == 0
    assert db.relocate_sources({str(tmp_path / "x.jpg"): str(tmp_path / "y.jpg")}) == 0
    assert db.source_paths() == {"face_a": path}


@pytest.mark.parametrize("cache_loaded", [False, True])
def test_remove_sources_deletes_only_the_faces_of_those_images(db, tmp_path, cache_loaded):
    doomed = str(tmp_path / "a.jpg")
    kept = str(tmp_path / "b.jpg")
    _add(db, "face_a", doomed, seed=1)
    _add(db, "face_b", kept, seed=2)
    db.close()
    if cache_loaded:
        db.count()

    assert db.remove_sources([doomed]) == 1

    assert db.source_paths() == {"face_b": kept}
    assert db.identify_person(_encoding(1), tolerance=0) == (None, None)
    assert _reopened(db) == {"face_b": kept}


def test_remove_sources_with_many_paths(db, tmp_path):
    paths = [str(tmp_path / f"{index}.jpg") for index in range(40)]
    for index, path in enumerate(paths):
        _add(db, f"face_{index}", path, seed=index)
    db.close()

    assert db.remove_sources(paths[:35]) == 35

    assert set(db.source_paths()) == {f"face_{index}" for index in range(35, 40)}


def test_remove_faces_keeps_a_face_whose_image_moved_meanwhile(db, tmp_path):
    gone = str(tmp_path / "gone.jpg")
    moved = str(tmp_path / "moved.jpg")
    _add(db, "face_gone", gone, seed=1)
    _add(db, "face_moved", moved, seed=2)
    found = db.source_paths()
    db.relocate_sources({moved: str(tmp_path / "elsewhere.jpg")})

    assert db.remove_faces(found) == 1

    assert db.source_paths() == {"face_moved": str(tmp_path / "elsewhere.jpg")}


def test_source_paths_skips_faces_without_origin(db, tmp_path):
    path = str(tmp_path / "a.jpg")
    _add(db, "face_a", path)
    assert db.add_face("face_old", _encoding(9), "Person/Old")

    assert db.source_paths() == {"face_a": path}


def test_helpers_do_nothing_without_a_database(tmp_path):
    db_dir = personrecognition.PERSON_RECOGNITION_PATH

    assert stored_person_recognition_db() is None
    assert relocate_face_sources({str(tmp_path / "a.jpg"): str(tmp_path / "b.jpg")}) == 0
    assert remove_face_sources([str(tmp_path / "a.jpg")]) == 0
    # Nothing is created for users who never used person recognition.
    assert not os.path.exists(db_dir)


def test_helpers_update_the_shared_database(tmp_path):
    shared = PersonRecognitionDB.get_instance()
    try:
        old = str(tmp_path / "a.jpg")
        new = str(tmp_path / "b.jpg")
        _add(shared, "face_a", old)

        assert stored_person_recognition_db() is shared
        assert relocate_face_sources({old: new}) == 1
        assert shared.source_paths() == {"face_a": new}
        assert remove_face_sources([new]) == 1
        assert shared.source_paths() == {}
    finally:
        shared.close()


def test_helpers_never_raise(monkeypatch, tmp_path):
    def broken(*_args):
        raise RuntimeError("broken database")

    shared = PersonRecognitionDB.get_instance()
    try:
        monkeypatch.setattr(shared, "relocate_sources", broken)
        monkeypatch.setattr(shared, "remove_sources", broken)

        assert relocate_face_sources({str(tmp_path / "a.jpg"): str(tmp_path / "b.jpg")}) == 0
        assert remove_face_sources([str(tmp_path / "a.jpg")]) == 0
    finally:
        shared.close()


def test_path_index_follows_the_records(db, tmp_path):
    """Faces are found by image without scanning every record."""
    first = str(tmp_path / "first.jpg")
    second = str(tmp_path / "second.jpg")
    _add(db, "a", first)
    _add(db, "b", first, region=OTHER_REGION)
    _add(db, "c", second, seed=2)
    # The same face again replaces only its own record.
    _add(db, "a2", first, seed=3)
    assert set(db.source_paths()) == {"a2", "b", "c"}
    assert db._faces_by_path == {first: {"a2", "b"}, second: {"c"}}

    moved = str(tmp_path / "moved.jpg")
    assert db.relocate_sources({first: moved}) == 2
    assert db._faces_by_path == {moved: {"a2", "b"}, second: {"c"}}

    assert db.remove_sources([second]) == 1
    assert db.remove_face("b")
    assert db._faces_by_path == {moved: {"a2"}}
    assert db.remove_face_by_source(moved, REGION) == 1
    assert db._faces_by_path == {}


def test_add_faces_stores_every_face_in_one_transaction(db, tmp_path, monkeypatch):
    path = str(tmp_path / "a.jpg")
    db.count()
    transactions = []
    begin = db._lmdb_env.begin

    class Env:
        def begin(self, *args, **kwargs):
            if kwargs.get("write"):
                transactions.append(kwargs)
            return begin(*args, **kwargs)

    monkeypatch.setattr(db, "_lmdb_env", Env())
    assert db.add_faces([
        ("face_1", _encoding(1), "Person/Ana", {"path": path, **REGION}),
        ("face_2", _encoding(2), "Person/Bea", {"path": path, **OTHER_REGION}),
        ("face_3", None, "Person/Bad", None),
        ("face_4", _encoding(4), "", None),
    ]) == [True, True, False, False]
    assert len(transactions) == 1
    monkeypatch.undo()
    assert _reopened(db) == {"face_1": path, "face_2": path}


def test_add_faces_replaces_an_earlier_face_of_the_same_call(db, tmp_path):
    # As with one add_face after another: the second face, on the same
    # region, replaces the first one, also before the commit.
    path = str(tmp_path / "a.jpg")
    _add(db, "face_old", path, tag="Person/Old", seed=5)
    assert db.add_faces([
        ("face_1", _encoding(1), "Person/Ana", {"path": path, **REGION}),
        ("face_2", _encoding(2), "Person/Bea", {"path": path, **REGION}),
    ]) == [True, True]
    assert db.source_paths() == {"face_2": path}
    assert db.identify_person(_encoding(2))[0] == "Person/Bea"
    assert db.identify_person(_encoding(5))[0] != "Person/Old"
    assert _reopened(db) == {"face_2": path}
