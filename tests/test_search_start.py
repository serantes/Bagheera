"""What Bagheera Search loads, and the short ways for ASCII names."""
import os
import random
import subprocess
import sys
import unicodedata

import pytest

from bagheerainfo.core import aliases, names_table
from bagheerainfo.core.catalog import Catalog, Harvest
from bagheerainfo.core.entities import Entity, EntityIndex
from bagheerainfo.core.log import LazyLogger
from bagheerasearch.core import baloo_library
from bagheerasearch.tools.baloo_tools.baloo_tools import (
    BalooTools, file_path_to_id, normalize_text)


# Each of them takes from one to ninety milliseconds of a search that takes
# seventy. "math" is a compiled module: it waits until the thread that loads
# Baloo's library ends.
SLOW_MODULES = ("dataclasses", "hashlib", "inspect", "logging", "math",
                "pathlib", "pyparsing", "tempfile", "typing", "bagheerainfo.core.store",
                "bagheerasearch.core.help_texts",
                "bagheerasearch.core.query_parser_lib.query_parser")


def _run(code):
    subprocess.run([sys.executable, "-S", "-c", code], check=True, env={
        "PYTHONPATH": ":".join(path for path in sys.path if path)})


def test_a_search_does_not_load_the_slow_modules():
    _run("import sys\n"
         "import bagheerasearch.core.app\n"
         "import bagheerasearch.core.search_lib\n"
         "from bagheerasearch.core.query_parser_lib import parse_date\n"
         "search = sys.modules['bagheerasearch.core.search_lib.search']\n"
         "parse_date('beach')\n"
         "assert search._having_filter('width>3')[0]({'width': 4})\n"
         f"loaded = [name for name in {SLOW_MODULES} if name in sys.modules]\n"
         "assert not loaded, loaded\n")


def test_a_search_for_a_person_does_not_load_the_slow_modules(tmp_path):
    index = EntityIndex([Entity(id="1", name="Arthur C. Clarke", aliases=["ACC"])])
    catalog = Catalog(Harvest(
        values={"Author": {"Arthur C. Clarke": [1]}}, index_mtime=1.0), index)
    path = str(tmp_path / "table.mdb")
    names_table.write_table(path, ["state"], index, catalog)
    _run("import sys\n"
         "import bagheerasearch.core.app\n"
         "import bagheerasearch.core.search_lib\n"
         "from bagheerainfo.core.names_table import open_table\n"
         "from bagheerasearch.tools.entity_tools import (\n"
         "    catalog_is_current, expand_entity_terms)\n"
         f"names = open_table({path!r}, ['state'])\n"
         "query = expand_entity_terms('person:ACC', names.index, names.catalog,\n"
         "                            catalog_is_current(names.catalog))\n"
         "assert 'Arthur C. Clarke' in query, query\n"
         f"loaded = [name for name in {SLOW_MODULES} if name in sys.modules]\n"
         "assert not loaded, loaded\n")


def test_lazy_logger(caplog):
    logger = LazyLogger("bagheera.lazy")
    logger.warning("missing %s", "x")
    assert caplog.record_tuples == [("bagheera.lazy", 30, "missing x")]


def test_library_is_looked_for_beside_the_package_first(monkeypatch):
    looked = []
    monkeypatch.setattr(baloo_library.os.path, "exists",
                        lambda path: looked.append(path) or len(looked) == 3)
    path = baloo_library.find_library()
    assert path == looked[-1] and path.endswith("/libbaloo_wrapper.so")
    assert "search_lib" in looked[0]


def test_missing_library_is_left_to_the_search(monkeypatch):
    monkeypatch.setattr(baloo_library.os.path, "exists", lambda path: False)
    with pytest.raises(FileNotFoundError, match="libbaloo_wrapper.so"):
        baloo_library.find_library()
    baloo_library.load_ahead()


def _long_normalize_text(text):
    text = unicodedata.normalize("NFD", text)
    return "".join(c for c in text if unicodedata.category(c) != "Mn").strip()


def _long_normalize_name(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    text = text.translate(aliases._KATAKANA_TO_HIRAGANA)
    text = "".join(char for char in unicodedata.normalize("NFD", text)
                   if not aliases._is_diacritic(char))
    return " ".join(unicodedata.normalize("NFC", text).split())


def test_ascii_names_are_normalized_as_the_others():
    rng = random.Random(1213)
    characters = [chr(code) for code in range(128)] + [" "] * 20
    texts = ["".join(rng.choices(characters, k=rng.randint(0, 12)))
             for _ in range(3000)]
    texts += ["Ángel  Ñúñez", " カタカナ ", "Straße", " x "]
    for text in texts:
        assert normalize_text.__wrapped__(text) == _long_normalize_text(text)
        assert aliases.normalize_name(text) == _long_normalize_name(text)
    assert aliases.normalize_name(None) == ""


def test_has_folder_id(tmp_path, monkeypatch):
    names = {}
    tools = BalooTools()
    monkeypatch.setattr(BalooTools, "_read_single_value",
                        lambda self, name, file_id: names.get(file_id))

    def add(path, parent):
        file_id = file_path_to_id(str(path)) or 1
        names[file_id] = parent.to_bytes(8, "little") + os.fsencode(path.name)
        return file_id

    parent = 0
    for folder in reversed([tmp_path, *tmp_path.parents][:-1]):
        parent = add(folder, parent)
    folder, link, new = (tmp_path / name for name in ("folder", "link", "new"))
    folder.mkdir()
    new.mkdir()
    link.symlink_to(folder)
    folder_id = add(folder, parent)
    assert tools.has_folder_id(str(tmp_path)) and tools.has_folder_id(str(folder))
    for path in (link, new, tmp_path / "missing"):
        assert not tools.has_folder_id(str(path))
    # The index still has the name and place it had before.
    names[folder_id] = parent.to_bytes(8, "little") + b"old name"
    assert not tools.has_folder_id(str(folder))
    # A folder inside itself, in a corrupted index.
    names[folder_id] = folder_id.to_bytes(8, "little") + b"folder"
    assert not tools.has_folder_id(str(folder))


@pytest.mark.parametrize("least, returned", [(6, 1), (7, 0)])
def test_memory_is_returned_after_a_big_response(monkeypatch, least, returned):
    import ctypes
    import importlib
    search_module = importlib.import_module("bagheerasearch.core.search_lib.search")
    buffer = ctypes.create_string_buffer(b"1a\0/a\0", 6)
    calls = []

    def raw_query(_query, size):
        size._obj.value = 6
        return ctypes.addressof(buffer)

    search_module._return_free_memory()
    monkeypatch.setattr(search_module, "_BIG_RESPONSE", least)
    monkeypatch.setattr(search_module, "_return_free_memory", lambda: calls.append(1))
    results = search_module.BagheeraSearcher._execute_raw_query(raw_query, b"{}")
    assert list(results) == [{"path": "/a", "id": "1a"}]
    assert len(calls) == returned
