"""The program that corrects the regions written by older versions."""
import hashlib
import os
import sqlite3

import pytest
from PIL import Image

pytest.importorskip("exiv2")

from bagheeraview import fixregions  # noqa: E402
from bagheeraview.core import constants, xmpmanager  # noqa: E402
from bagheeraview.core.regionutils import shown_region, stored_region  # noqa: E402
from bagheeraview.core.xmpmanager import XmpManager  # noqa: E402
from test_region_standard import (  # noqa: E402
    BOX, box, copied, metadata, stored_box, write)

ANA = dict(BOX, name="Ana", type="Face")
SIZE = (40, 30)


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    folder = tmp_path / "data"
    monkeypatch.setattr(constants, "APP_DATA_DIR", str(folder))
    monkeypatch.setattr(constants, "CACHE_PATH", str(folder / "thumbnails"))
    return folder


@pytest.fixture
def photo(tmp_path):
    (tmp_path / "photos").mkdir()

    def create(name="photo.jpg", **data):
        path = str(tmp_path / "photos" / name)
        Image.new("RGB", SIZE, "red").save(path)
        if data:
            write(path, **data)
        return path
    return create


def content(path):
    with open(path, "rb") as file:
        return hashlib.sha256(file.read()).digest()


def run(*arguments):
    return fixregions.main([*arguments, "--jobs", "1"])


@pytest.mark.parametrize("data, problems", [
    ({}, set()),
    ({"regions": [ANA], "size": SIZE}, set()),
    ({"regions": [ANA]}, {"size"}),
    ({"regions": [ANA], "size": (30, 40)}, {"size"}),
    ({"regions": [dict(ANA, name="Person/Ana")], "size": SIZE}, {"names"}),
    ({"regions": [ANA], "size": SIZE, "copy": [("Ana", BOX)]}, set()),
    ({"regions": [ANA], "size": SIZE, "copy": [("Eva", BOX)]}, {"copy"}),
    ({"regions": [ANA], "size": SIZE, "copy": [("Ana", dict(BOX, x=.7))]}, {"copy"}),
    ({"regions": [ANA], "size": SIZE,
      "copy": [("Ana", BOX), ("Eva", dict(BOX, x=.7))]}, {"copy"}),
    # People without a place are not regions.
    ({"regions": [ANA], "size": SIZE, "copy": [("Ana", BOX), ("Eva", None)]}, set()),
    ({"orientation": 6, "regions": [ANA]}, {"position", "size"}),
    ({"orientation": 6, "regions": [ANA], "size": SIZE, "mark": True}, set()),
])
def test_problems(photo, data, problems):
    assert fixregions.find_problems(photo(**data)) == problems


def test_the_regions_of_bagheera_win(photo):
    """Each region ends where Bagheera showed it, and digiKam gets the same."""
    other = {"x": .6, "y": .7, "w": .1, "h": .15}
    old = {"x": .9, "y": .9, "w": .1, "h": .1}
    path = photo(
        orientation=8, size=SIZE,
        regions=[dict(BOX, name="Hanako", type="Face"),
                 dict(other, name="Person/Eva", type="Face"),
                 dict(other, name="Eva", type="Body")],
        copy=[("Ana", BOX), ("Eva", old)], other={"Xmp.dc.source": "book"})
    os.utime(path, (1_600_000_000, 1_600_000_000))

    assert run("--apply", path) == 0

    assert stored_box(path, 1) == box(BOX)  # Written by digiKam, renamed here.
    assert stored_box(path, 2) == box(stored_region(other, 8))
    hanako, eva, body = XmpManager.load_regions(path, strict=True)
    assert [hanako[side] for side in "xywh"] == box(shown_region(BOX, 8))
    assert [eva[side] for side in "xywh"] == box(other)
    assert (eva["name"], body["type"]) == ("Eva", "Body")
    assert [name for name, _box in copied(path)] == ["Hanako", "Eva"]
    assert metadata(path)["Xmp.dc.source"] == "book"
    assert os.stat(path).st_mtime == 1_600_000_000
    assert fixregions.find_problems(path) == set()


def test_correcting_twice_changes_nothing(photo):
    path = photo(orientation=6, regions=[ANA])
    assert run("--apply", path) == 0
    before = content(path)
    assert run("--apply", path) == 0
    assert content(path) == before


def test_only_tells_what_it_finds(photo, capsys, data_dir):
    path = photo(orientation=6, regions=[ANA])
    before = content(path)
    assert run("--list", path) == 0
    output = capsys.readouterr().out
    assert "Photos to correct: 1" in output
    assert f"position,size\t{path}" in output
    assert content(path) == before
    assert not (data_dir / "region-fixes.db").exists()


def test_chosen_problems(photo):
    turned = photo("turned.jpg", orientation=6, regions=[ANA])
    plain = photo("plain.jpg", regions=[ANA])
    before = content(plain)
    assert run("--apply", "--only", "position", os.path.dirname(plain)) == 0
    assert content(plain) == before
    # Nothing is left to correct in a photo that is written.
    assert fixregions.find_problems(turned) == set()
    with pytest.raises(SystemExit):
        run("--only", "other", plain)


@pytest.mark.parametrize("extension", ["jpg", "png", "tif", "webp"])
def test_undo(photo, extension, capsys):
    path = photo(f"photo.{extension}", regions=[dict(ANA, name="Person/Ana")],
                 copy=[("Eva", BOX)], other={"Xmp.dc.source": "book"})
    packet = xmpmanager.open_metadata(path, xmpmanager.exiv2).xmpPacket()
    assert run("--apply", path) == 0
    assert metadata(path)["Xmp.dc.source"] == "book"
    assert xmpmanager.open_metadata(path, xmpmanager.exiv2).xmpPacket() != packet
    assert run("--undo") == 0
    assert xmpmanager.open_metadata(path, xmpmanager.exiv2).xmpPacket() == packet
    capsys.readouterr()
    assert run("--undo") == 0
    assert "Photos as they were: 0" in capsys.readouterr().out


def test_undo_keeps_later_changes(photo, capsys):
    path = photo(regions=[ANA])
    run("--apply", path)
    XmpManager.save_regions(path, [dict(ANA, name="Eva")])
    before = content(path)
    assert run("--undo") == 1
    assert "has changed since" in capsys.readouterr().err
    assert content(path) == before


@pytest.mark.parametrize("damage", ["regions", "metadata", "pixels"])
def test_a_wrong_copy_does_not_replace_the_photo(
        photo, monkeypatch, capsys, damage, data_dir):
    path = photo(regions=[ANA])
    before = content(path)
    write_regions = XmpManager.write_regions

    def wrong(temporary, regions, **options):
        if damage == "regions":
            regions = []
        write_regions(temporary, regions, **options)
        if damage == "metadata":
            write(temporary, other={"Xmp.dc.source": "other"})
        elif damage == "pixels":
            with open(temporary, "r+b") as file:
                file.seek(-10, os.SEEK_END)
                file.write(b"\0")

    monkeypatch.setattr(XmpManager, "write_regions", staticmethod(wrong))
    assert run("--apply", path) == 1
    assert "not right" in capsys.readouterr().err
    assert content(path) == before
    with sqlite3.connect(data_dir / "region-fixes.db") as db:
        assert db.execute("SELECT count(*) FROM fixes").fetchone() == (0,)


def test_the_photos_are_those_the_viewer_knows(photo, data_dir):
    import lmdb
    from struct import pack
    with_regions, without = photo("one.jpg", regions=[ANA]), photo("two.jpg")
    os.makedirs(constants.CACHE_PATH)
    env = lmdb.open(constants.CACHE_PATH, max_dbs=5)
    with env.begin(write=True) as txn:
        regions = env.open_db(b"regions", txn=txn)
        for key, path, payload in (
                (b"1", with_regions, b'[[0,"Face","Ana",0.1,0.1,0.1,0.1]]'),
                (b"2", without, b"[]"),
                (b"3", "/gone.jpg", b'[[0,"Face","Eva",0.1,0.1,0.1,0.1]]')):
            name = os.fsencode(path)
            txn.put(key, pack("d", 0) + pack("I", len(name)) + name + payload,
                    db=regions)
    env.close()
    assert fixregions.known_files(constants.CACHE_PATH) == [with_regions, "/gone.jpg"]
    assert run("--apply") == 0
    assert fixregions.find_problems(with_regions) == set()


def test_unreadable_photo_is_reported(photo, capsys):
    path = photo()
    with open(path, "wb") as file:
        file.write(b"not an image")
    assert run("--apply", path, "/gone.jpg") == 1
    captured = capsys.readouterr()
    assert path in captured.err
    assert "no longer exist: 1" in captured.out
