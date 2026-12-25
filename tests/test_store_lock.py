"""Two searches of one process read the tag information store at once."""
import threading

import lmdb
import pytest

from bagheerainfo.core import store as store_module
from bagheerainfo.core.store_lock import STORE_LOCK
from bagheerasearch.tools.alias_tools import alias_tools
from bagheerasearch.tools.entity_tools import entity_tools


@pytest.fixture
def path(tmp_path):
    """A store with an alias, that this process has not open."""
    path = str(tmp_path / "info")
    store = store_module.TagInformationStore(path)
    store.set_aliases("Travel/Japan", ["Nihon"])
    store.env.close()
    return path


READERS = [
    lambda path: alias_tools.load_alias_index(path).tags_for("Nihon"),
    entity_tools._last_transaction,
    entity_tools._read_entities,
]


@pytest.mark.parametrize("read", READERS)
def test_a_reader_waits_for_the_other_one(path, read):
    expected = read(path)
    found = []
    thread = threading.Thread(target=lambda: found.append(read(path)))
    with STORE_LOCK, lmdb.open(path, readonly=True, max_dbs=8, create=False):
        thread.start()
        thread.join(0.1)
        assert thread.is_alive()
    thread.join(5)
    assert found == [expected]


def test_the_alias_is_read(path):
    assert READERS[0](path) == ["Travel/Japan"]


def test_the_store_is_not_opened_while_a_search_reads_it(path):
    opened = []
    thread = threading.Thread(
        target=lambda: opened.append(store_module.get_store(path)))
    with STORE_LOCK, lmdb.open(path, readonly=True, max_dbs=8, create=False):
        thread.start()
        thread.join(0.1)
        assert thread.is_alive()
    thread.join(5)
    # The searches use it from then on.
    assert READERS[0](path) == ["Travel/Japan"]
    assert opened[0].path == path
