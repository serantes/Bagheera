"""A deleted folder is told from one on a drive that is not mounted."""
import json
import os
import shutil

import pytest

from bagheeraview.core import mounts
from bagheeraview.core.utils import check_paths


@pytest.fixture
def tables(tmp_path, monkeypatch):
    """Replace the system tables; returns a function to set the mounts."""
    monkeypatch.setattr(mounts, "_MOUNTS_FILE", str(tmp_path / "mountinfo"))
    monkeypatch.setattr(mounts, "_FSTAB_FILE", str(tmp_path / "fstab"))
    monkeypatch.setattr(mounts, "MOUNT_POINTS_PATH",
                        str(tmp_path / "data" / "mount_points.json"))
    (tmp_path / "fstab").write_text("# comment\nUUID=1 / xfs defaults 0 0\n")

    def set_mounts(**points):
        lines = ["1 0 8:1 / / rw,relatime shared:1 - xfs /dev/sda1 rw"]
        for name, kind in points.items():
            point = str(tmp_path / name).replace(" ", "\\040")
            lines.append(f"2 1 0:50 / {point} rw - {kind} source rw")
        (tmp_path / "mountinfo").write_text("\n".join(lines) + "\n")

    set_mounts()
    return set_mounts


@pytest.fixture
def device(tmp_path):
    return {os.stat(tmp_path).st_dev}


def _deleted(folder, device):
    return mounts.MountTable().folder_was_deleted(str(folder), device)


def test_deleted_and_emptied_folders(tables, tmp_path, device):
    (tmp_path / "photos").mkdir()
    assert _deleted(tmp_path / "photos", device)
    assert _deleted(tmp_path / "gone" / "2020", device)


def test_the_disk_must_be_the_one_that_had_the_files(tables, tmp_path, device):
    assert not _deleted(tmp_path / "gone", {max(device) + 1})
    assert not _deleted(tmp_path / "gone", set())


def test_declared_mount_points(tables, tmp_path, device):
    (tmp_path / "fstab").write_text(f"nas:/x {tmp_path}/nas nfs noauto 0 0\n")
    assert not _deleted(tmp_path / "nas", device)
    assert not _deleted(tmp_path / "nas" / "2020", device)
    assert _deleted(tmp_path / "nasty", device)


def test_mount_points_seen_before(tables, tmp_path, device):
    """A drive mounted by hand is in no table once it is unmounted."""
    (tmp_path / "drive").mkdir()
    (tmp_path / "drive" / "other").touch()
    tables(drive="xfs")
    mounts.remember_mount_points()
    assert _deleted(tmp_path / "drive" / "gone", device)
    tables()
    assert not _deleted(tmp_path / "drive" / "gone", device)
    # Waiting to be mounted is not mounted.
    tables(drive="autofs")
    assert not _deleted(tmp_path / "drive" / "gone", device)


def test_a_link_to_an_unmounted_drive(tables, tmp_path, device):
    (tmp_path / "drive").mkdir()
    mounts.remember_mount_points([str(tmp_path / "drive")])
    (tmp_path / "link").symlink_to(tmp_path / "drive")
    assert not _deleted(tmp_path / "link" / "2020", device)
    (tmp_path / "broken").symlink_to(tmp_path / "nothing")
    assert not _deleted(tmp_path / "broken" / "2020", device)


@pytest.mark.parametrize("kind", ["xfs", "nfs4"])
def test_an_empty_disk_proves_nothing(tables, tmp_path, device, kind):
    """The server of a share may be the one that lost its disk."""
    (tmp_path / "share").mkdir()
    tables(share=kind)
    assert not _deleted(tmp_path / "share", device)
    assert not _deleted(tmp_path / "share" / "2020", device)
    (tmp_path / "share" / "empty").mkdir()
    assert _deleted(tmp_path / "share" / "2020", device)
    assert _deleted(tmp_path / "share" / "empty", device) == (kind == "xfs")


def test_folders_for_removable_drives(tables, tmp_path, device, monkeypatch):
    root = tmp_path / "media"
    (root / "other").mkdir(parents=True)
    (root / "other" / "file").touch()
    monkeypatch.setattr(mounts, "_REMOVABLE_ROOTS", (str(root),))
    assert not _deleted(root / "drive" / "2020", device)
    assert not _deleted(root / "other" / "2020", device)
    tables(**{"media/other": "xfs"})
    assert _deleted(root / "other" / "2020", device)


def test_nothing_is_deleted_without_the_tables(tables, tmp_path, device):
    record = tmp_path / "data" / "mount_points.json"
    assert _deleted(tmp_path / "gone", device)
    record.parent.mkdir()
    record.write_text("damaged")
    assert not _deleted(tmp_path / "gone", device)
    record.unlink()
    (tmp_path / "mountinfo").unlink()
    assert not _deleted(tmp_path / "gone", device)


def test_remembered_mount_points(tables, tmp_path):
    tables(**{"my drive": "xfs"})
    mounts.remember_mount_points()
    record = tmp_path / "data" / "mount_points.json"
    assert json.loads(record.read_text()) == [str(tmp_path / "my drive")]


def test_check_paths_uses_the_devices(tables, tmp_path, device):
    folder = tmp_path / "photos"
    folder.mkdir()
    path = str(folder / "a.jpg")
    shutil.rmtree(folder)
    assert check_paths([path]).unavailable == {path}
    assert check_paths([path], devices={path: device}).gone == {path}
    other = {max(device) + 1}
    assert check_paths([path], devices={path: other}).unavailable == {path}
