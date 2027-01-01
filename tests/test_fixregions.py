"""The program that corrects the regions written by older versions."""
import hashlib
import os
import re
import signal
import sqlite3
import struct
from contextlib import closing
from types import SimpleNamespace

import pytest
from PIL import Image
from PIL.PngImagePlugin import PngInfo

pytest.importorskip("exiv2")

from bagheeraview import fixregions  # noqa: E402
from bagheeraview.core import (  # noqa: E402
    constants, duplicatecache, embeddingcache, metadatamanager, xmpmanager)
from bagheeraview.core.duplicatecache import (  # noqa: E402
    DuplicateCache, DuplicateDetector)
from bagheeraview.core.filerewrites import FileState  # noqa: E402
from bagheeraview.core.regionutils import shown_region, stored_region  # noqa: E402
from bagheeraview.core.xmpmanager import XmpManager  # noqa: E402
from test_region_standard import (  # noqa: E402
    BOX, STORED, box, copied, metadata, stored_box, use_standard_prefix, write)

exiv2 = xmpmanager.exiv2
ANA = dict(BOX, name="Ana", type="Face")
SIZE = (40, 30)


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    folder = tmp_path / "data"
    monkeypatch.setattr(constants, "APP_DATA_DIR", str(folder))
    monkeypatch.setattr(constants, "CACHE_PATH", str(folder / "thumbnails"))
    for module in (constants, duplicatecache):
        monkeypatch.setattr(
            module, "DUPLICATE_CACHE_PATH", str(folder / "duplicates"))
    monkeypatch.setattr(
        embeddingcache, "FAISS_EMBEDDINGS_DB_PATH", str(folder / "vectors.db"))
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
    ({"regions": [ANA, dict(ANA, type="Body")], "size": SIZE}, {"types"}),
    ({"regions": [ANA, dict(ANA, type="Other")], "size": SIZE}, set()),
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
    assert f"{STORED}[3]/mwg-rs:Type" not in metadata(path)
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


@pytest.mark.parametrize("region_type", ["Face", "Body"])
def test_a_place_with_the_prefix_of_the_standard(photo, region_type, capsys):
    """exiv2 gives it another name after writing IPTC regions."""
    place = "Xmp.iptcExt.LocationCreated"
    path = photo(regions=[dict(ANA, type=region_type)], other={
        place: exiv2.XmpTextValue('type="Bag"'),
        f"{place}[1]/iptcExt:CountryName": "Exampleland"})
    use_standard_prefix(path)
    original = metadatamanager.read_xmp_packet(path, exiv2)
    assert f"{place}[1]/Iptc4xmpExt:CountryName" in metadata(path)
    assert run("--apply", path) == 0
    assert not fixregions.find_problems(path)
    written = metadatamanager.open_metadata(path, exiv2)
    assert [datum.toString() for datum in written.xmpData()
            if datum.key() == f"{place}[1]/iptcExt:CountryName"] == ["Exampleland"]
    region, = XmpManager.load_regions(path)
    assert region["type"] == region_type
    assert run("--undo") == 0
    assert metadatamanager.read_xmp_packet(path, exiv2) == original


def test_undo_keeps_later_changes(photo, capsys):
    path = photo(regions=[ANA])
    run("--apply", path)
    XmpManager.save_regions(path, [dict(ANA, name="Eva")])
    before = content(path)
    assert run("--undo") == 1
    assert "has changed since" in capsys.readouterr().err
    assert content(path) == before


# The photos whose XMP data cannot be read.

def packet_of(path):
    """Return the XMP data as they are in the file."""
    with open(path, "rb") as file:
        data = file.read()
    end = b'<?xpacket end="w"?>'
    return data[data.index(b"<?xpacket begin"):data.index(end) + len(end)].decode()


def change_packet(path, change):
    """Write XMP data as it is, even if it is wrong."""
    packet = packet_of(path)
    changed = change(packet)
    assert changed != packet
    with open(path, "rb") as file:
        data = file.read()
    old, new = packet.encode(), changed.encode()
    assert data.count(old) == 1
    start = data.index(old)
    # The size is before the 29 bytes that say what it is.
    size = struct.pack(">H", 2 + 29 + len(new))
    with open(path, "wb") as file:
        file.write(data[:start - 31] + size + data[start - 29:start] + new
                   + data[start + len(old):])
    assert packet_of(path) == changed
    assert metadata(path) == {}
    return changed


def undeclare(path, prefix="MP"):
    """Remove the declaration of a prefix, as in the damaged photos."""
    return change_packet(
        path, lambda packet: re.sub(rf'\s+xmlns:{prefix}="[^"]*"', "", packet))


def test_unreadable_xmp_is_repaired(photo, capsys):
    path = photo(regions=[ANA], size=SIZE, copy=[("Ana", BOX)],
                 other={"Xmp.dc.source": "book"})
    original = metadata(path)
    damaged = undeclare(path)
    with open(path, "rb") as file:
        data = file.read()
    os.utime(path, ns=(1_600_000_000_123_456_789, 1_600_000_000_123_456_789))
    assert fixregions.find_problems(path) == {"unreadable"}

    assert run("--apply", path) == 0
    assert "(unreadable): 1" in capsys.readouterr().out
    assert metadata(path) == original
    # Nothing else changes in the file, but the size of the XMP data.
    declaration = b' xmlns:MP="http://ns.microsoft.com/photo/1.2/"'
    with open(path, "rb") as file:
        repaired = file.read()
    start = data.index(damaged.encode()) - 31
    assert repaired.count(declaration) == 1
    assert repaired.replace(declaration, b"")[start + 2:] == data[start + 2:]
    assert repaired[:start] == data[:start]
    assert fixregions.find_problems(path) == set()
    region, = XmpManager.load_regions(path, strict=True)
    assert region["name"] == "Ana"
    assert os.stat(path).st_mtime_ns == 1_600_000_000_123_456_789

    assert run("--undo") == 0
    with open(path, "rb") as file:
        assert file.read() == data
    assert fixregions.find_problems(path) == {"unreadable"}
    assert os.stat(path).st_mtime_ns == 1_600_000_000_123_456_789


def test_the_regions_of_a_repaired_photo_are_corrected_too(photo):
    path = photo(orientation=6, regions=[dict(ANA, name="Person/Ana")],
                 copy=[("Eva", BOX)], other={"Xmp.dc.source": "book"})
    damaged = undeclare(path)
    assert run("--apply", path) == 0
    assert fixregions.find_problems(path) == set()
    region, = XmpManager.load_regions(path, strict=True)
    assert region["name"] == "Ana"
    assert [name for name, _box in copied(path)] == ["Ana"]
    assert metadata(path)["Xmp.dc.source"] == "book"
    assert run("--undo") == 0
    assert packet_of(path) == damaged


def test_a_photo_without_a_place_for_its_faces_is_repaired(photo):
    """It has no regions, but the rest of its XMP data could not be read."""
    path = photo(copy=[("Ana", None)], other={"Xmp.dc.source": "book"})
    undeclare(path)
    assert fixregions.find_problems(path) == {"unreadable"}
    assert run("--apply", path) == 0
    assert metadata(path)["Xmp.dc.source"] == "book"
    assert copied(path) == [("Ana", None)]


def test_all_the_prefixes_of_the_copy_may_be_missing(photo):
    path = photo(regions=[ANA], size=SIZE, copy=[("Ana", BOX)])
    data = metadata(path)
    change_packet(path, lambda packet: re.sub(
        r'\s+xmlns:MP(RI|Reg)?="[^"]*"', "", packet))
    assert run("--apply", path) == 0
    assert metadata(path) == data


@pytest.mark.parametrize("change", [
    lambda packet: re.sub(r'\s+xmlns:dc="[^"]*"', "", packet),
    lambda packet: re.sub(r'\s+xmlns:(dc|MP)="[^"]*"', "", packet),
    lambda packet: packet.replace("</rdf:RDF>", ""),
], ids=["another prefix", "both", "incomplete"])
def test_other_damages_are_only_reported(photo, capsys, change):
    path = photo(regions=[ANA], copy=[("Ana", BOX)], other={"Xmp.dc.source": "book"})
    change_packet(path, change)
    before = content(path)
    assert run("--apply", path) == 1
    assert "cannot be read" in capsys.readouterr().err
    assert content(path) == before


def test_other_formats_are_only_reported(photo, capsys):
    path = photo(regions=[ANA], copy=[("Ana", BOX)])
    damaged = undeclare(path)
    path = photo("photo.png")
    text = PngInfo()
    text.add_itxt("XML:com.adobe.xmp", damaged)
    with Image.open(path) as image:
        image.save(path, pnginfo=text)
    before = content(path)
    assert run("--apply", path) == 1
    assert "cannot be read" in capsys.readouterr().err
    assert content(path) == before


def test_a_repaired_packet_that_does_not_fit_is_not_written(photo, capsys):
    path = photo(regions=[ANA], size=SIZE, copy=[("Ana", BOX)])
    declared = len(packet_of(path).encode())
    # The padding takes all the room that the format gives.
    change_packet(path, lambda packet: re.sub(
        r'\s+xmlns:MP="[^"]*"', "", packet).replace(
            "<?xpacket end", " " * (65533 - 29 - declared + 40) + "<?xpacket end"))
    before = content(path)
    assert run("--apply", path) == 1
    assert path in capsys.readouterr().err
    assert content(path) == before


def test_a_wrong_repair_does_not_replace_the_photo(photo, monkeypatch, capsys):
    path = photo(regions=[ANA], size=SIZE, copy=[("Ana", BOX)])
    undeclare(path)
    before = content(path)
    write_packet = fixregions._write_jpeg_packet
    monkeypatch.setattr(
        fixregions, "_write_jpeg_packet",
        lambda temporary, packet: (
            write_packet(temporary, packet), os.truncate(
                temporary, os.path.getsize(temporary) - 10)))
    assert run("--apply", path) == 1
    assert "not right" in capsys.readouterr().err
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
    assert fixregions.known_files(constants.CACHE_PATH) == [
        with_regions, without, "/gone.jpg"]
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


# What Bagheera knows of the photos.

@pytest.fixture
def pair(photo, qapp):
    """Two photos that are duplicates and need to be corrected."""
    paths = []
    for name in ("one.jpg", "two.jpg"):
        path = photo(name)
        image = Image.new("RGB", (64, 48), "white")
        image.paste("navy", (8, 8, 40, 30))
        image.save(path, quality=95)
        write(path, regions=[ANA, dict(ANA, type="Body")])
        paths.append(path)
    return paths


@pytest.fixture
def cache():
    """Open the duplicate cache, only while it is used."""
    def use(function):
        duplicates = DuplicateCache()
        try:
            return function(duplicates)
        finally:
            duplicates.lmdb_close()
    return use


class InlinePool:
    def maxThreadCount(self):
        return 2

    def start(self, worker):
        worker.run()


def detect(paths):
    """Return a function that looks for duplicates and gives the pairs."""
    def scan(duplicates):
        found = []
        detector = DuplicateDetector(
            paths, duplicates, SimpleNamespace(get_pool=InlinePool), color_check=False)
        detector.duplicates_found.connect(found.extend)
        detector.run()
        return [{dup.path1, dup.path2} for dup in found]
    return scan


@pytest.mark.parametrize("updated, undo", [
    (True, False), (True, True), (False, False)])
def test_ignored_pairs_are_kept(
        pair, cache, monkeypatch, updated, undo):
    """Without updating the data of Bagheera, the pair would come back."""
    scan = detect(pair)
    assert cache(scan) == [set(pair)]
    assert cache(lambda duplicates: duplicates.mark_as_exception(*pair, True, 100))
    assert cache(scan) == []
    if not updated:
        monkeypatch.setattr(fixregions, "update_bagheera", lambda _journal: None)
    assert run("--apply", *pair) == 0
    if undo:
        assert run("--undo") == 0
    assert cache(scan) == ([] if updated else [set(pair)])
    assert cache(lambda duplicates: len(
        duplicates.get_all_exceptions_set())) == (1 if updated else 0)


def test_photos_are_not_analyzed_again(pair, cache, monkeypatch):
    hashed = []
    run_worker = duplicatecache.HashWorker.run
    monkeypatch.setattr(
        duplicatecache.HashWorker, "run",
        lambda worker: (hashed.append(worker.path), run_worker(worker)))
    scan = detect(pair)
    cache(scan)
    assert sorted(hashed) == sorted(pair)
    hashed.clear()

    def states(duplicates):
        with duplicates._lmdb_env.begin() as txn:
            return [txn.get(key, db=duplicates._pending_db) for key in (
                duplicatecache._SCAN_STATES_KEY,
                duplicatecache._SCAN_CONTENT_STATES_KEY)]

    assert run("--apply", *pair) == 0
    updated = cache(states)
    cache(scan)
    assert hashed == []
    assert updated == cache(states)  # As the scan leaves them.


def test_data_that_was_not_valid_stays_so(pair, cache):
    """The contents of a photo changed after ignoring it."""
    cache(lambda duplicates: duplicates.mark_as_exception(*pair, True, 100))
    Image.new("RGB", (64, 48), "red").save(pair[0])
    write(pair[0], regions=[ANA])
    assert run("--apply", *pair) == 0
    assert cache(lambda duplicates: duplicates.is_exception(*pair)) is False


def test_tags_changed_before_and_after_do_not_matter(pair, cache):
    cache(lambda duplicates: duplicates.mark_as_exception(*pair, True, 100))
    os.chmod(pair[0], 0o600)  # As a tag, it only changes the change time.
    assert run("--apply", *pair) == 0
    assert cache(lambda duplicates: duplicates.is_exception(*pair)) is True
    os.chmod(pair[1], 0o600)  # Now its contents are compared.
    assert cache(lambda duplicates: duplicates.is_exception(*pair)) is True


def test_pixel_verified_pairs_are_kept(pair, cache):
    def stamps(*_args):
        return tuple(duplicatecache._content_stamp(path) for path in pair)

    cache(lambda duplicates: duplicates.set_pixel_verified_pairs(
        {tuple(pair): stamps()}))
    old = stamps()
    assert run("--apply", *pair) == 0
    assert stamps() != old
    assert cache(DuplicateCache.pixel_verified_pairs) == {tuple(pair): stamps()}


@pytest.mark.parametrize("vector, tagged, kept", [
    (b"vector", False, True), (b"vector", True, True),
    (None, False, True), (None, True, False)])
def test_similarity_vectors_are_kept(photo, vector, tagged, kept):
    path, other = photo("one.jpg", regions=[ANA]), photo("two.jpg")
    os.makedirs(constants.APP_DATA_DIR)
    with closing(sqlite3.connect(embeddingcache.FAISS_EMBEDDINGS_DB_PATH)) as db, db:
        db.execute("CREATE TABLE embeddings (path TEXT PRIMARY KEY, mtime REAL, "
                   "embedding BLOB)")
        embeddingcache.ensure_generation_table(db)
        for name in (path, other):
            db.execute("INSERT INTO embeddings VALUES (?, NULL, ?)", (name, vector))
            db.execute("INSERT INTO embedding_file_states VALUES (?, ?)",
                       (name, FileState.of(os.stat(name)).stamp))
    untouched = FileState.of(os.stat(other)).stamp
    if tagged:
        os.chmod(path, 0o600)
    assert run("--apply", path) == 0
    with closing(sqlite3.connect(embeddingcache.FAISS_EMBEDDINGS_DB_PATH)) as db:
        stored = dict(db.execute("SELECT path, stamp FROM embedding_file_states"))
    assert (stored[path] == FileState.of(os.stat(path)).stamp) is kept
    assert stored[other] == untouched


@pytest.mark.parametrize("unreadable", [False, True])
def test_the_viewer_does_not_read_the_photos_again(photo, unreadable):
    import lmdb
    from bagheeraview.core.regionutils import (
        file_cache_key, regions_from_dicts, regions_to_json)
    path = photo(regions=[dict(ANA, name="Person/Ana")], copy=[("Ana", BOX)])
    if unreadable:
        undeclare(path)
    stat = os.stat(path)
    key = file_cache_key(stat.st_dev, stat.st_ino).encode()
    name = os.fsencode(path)
    os.makedirs(constants.CACHE_PATH)
    start = struct.pack("d", stat.st_ctime)
    length = struct.pack("I", len(name)) + name
    with lmdb.open(constants.CACHE_PATH, max_dbs=5) as env:
        for table, record in (
                (b"metadata", start + b"\x08" + length + b"Person/Ana"),
                (b"regions", start + length + (b"[]" if unreadable else b"[1]"))):
            with env.begin(write=True) as txn:
                txn.put(key, record, db=env.open_db(table, txn=txn))
    assert run("--apply", path) == 0
    with lmdb.open(constants.CACHE_PATH, max_dbs=5) as env, env.begin() as txn:
        tags, regions = (
            txn.get(key, db=env.open_db(table, txn=txn, create=False))
            for table in (b"metadata", b"regions"))
    for record in (tags, regions):
        # The viewer also allows a difference of a millisecond.
        assert struct.unpack_from("d", record)[0] == pytest.approx(
            os.stat(path).st_ctime, rel=0, abs=1e-4)
    assert tags[8:] == b"\x08" + length + b"Person/Ana"
    assert regions[8:] == length + regions_to_json(
        regions_from_dicts(XmpManager.load_regions(path)))
    assert b'"Ana"' in regions


@pytest.mark.parametrize("number", [signal.SIGINT, signal.SIGTERM])
def test_stopping_finishes_the_photo(pair, cache, monkeypatch, number, capsys):
    """Also the ignored pairs are kept, and the next run goes on."""
    cache(lambda duplicates: duplicates.mark_as_exception(*pair, True, 100))
    note_write = fixregions.Journal.note_write

    def interrupted(*args):
        note_write(*args)
        os.kill(os.getpid(), number)  # The photo is about to be written.

    with monkeypatch.context() as patch:
        patch.setattr(fixregions.Journal, "note_write", interrupted)
        handler = signal.getsignal(number)
        assert run("--apply", *pair) == 130
    assert signal.getsignal(number) is handler
    assert "Corrected photos: 1" in capsys.readouterr().out
    assert sorted(map(len, map(fixregions.find_problems, pair))) == [0, 2]
    assert cache(lambda duplicates: duplicates.is_exception(*pair)) is True
    assert run("--apply", *pair) == 0
    assert cache(lambda duplicates: duplicates.is_exception(*pair)) is True


def test_an_update_that_failed_is_done_the_next_time(
        pair, cache, monkeypatch, capsys):
    import lmdb
    cache(lambda duplicates: duplicates.mark_as_exception(*pair, True, 100))

    def fail(*_args):
        raise lmdb.DiskError("no space left")

    with monkeypatch.context() as patch:
        patch.setattr(DuplicateCache, "keep_rewritten_files", fail)
        assert run("--apply", *pair) == 1
    assert "no space left" in capsys.readouterr().err
    assert run("--apply", *pair) == 0  # There is nothing to correct.
    assert cache(lambda duplicates: duplicates.is_exception(*pair)) is True
    with closing(sqlite3.connect(
            os.path.join(constants.APP_DATA_DIR, "region-fixes.db"))) as db:
        assert db.execute("SELECT count(*) FROM writes").fetchone() == (0,)


def test_many_photos_update_the_data_in_parts(photo, monkeypatch):
    sizes = []
    update = fixregions.update_bagheera
    monkeypatch.setattr(fixregions, "_UPDATE_EVERY", 2)
    monkeypatch.setattr(fixregions, "update_bagheera", lambda journal: (
        sizes.append(len(journal.writes())), update(journal)))
    paths = [photo(f"{i}.jpg", regions=[ANA]) for i in range(5)]
    assert run("--apply", *paths) == 0
    assert sizes == [0, 2, 2, 1]


def test_another_name_of_a_file_is_not_written_twice(photo, capsys):
    path = photo(regions=[ANA])
    os.link(path, path + ".jpg")
    assert run("--apply", path, path + ".jpg") == 0
    assert "Corrected photos: 1" in capsys.readouterr().out
