"""HAVING conditions on tags: "tags:text" looked for by Baloo, and one
evaluation for each different value of the extended attributes."""
import importlib
import random
import re

import pytest

from bagheerasearch.core.search_lib.search import (
    BagheeraSearcher, EvaluateExpression, _having_filter)
from bagheerasearch.tools.alias_tools import AliasIndex
from bagheerasearch.tools.baloo_tools import BalooTools
from bagheerasearch.tools.baloo_tools.baloo_tools import normalize_text

# The package exports a function called search too.
search_module = importlib.import_module("bagheerasearch.core.search_lib.search")

TAGS = ["Travel/Paris", "Travel/Xapón/Kyoto", "Person/María Callas", "AI",
        "Sci-Fi", "Person/Pat O'Brien", "Comparison", "Science_Fiction"]


@pytest.fixture
def searcher(monkeypatch):
    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper",
                        lambda self, path: None)
    monkeypatch.setattr(search_module, "list_tags", lambda: TAGS)
    return BagheeraSearcher()


def narrowed(searcher, expression):
    return searcher._narrowed_query("", EvaluateExpression().compile(expression))


@pytest.mark.parametrize(("expression", "expected"), [
    # The words that have the text, anywhere.
    ("tags:pari", "((tags:paris) OR (tags:comparison))"),
    # One word for all the tags that share it.
    ("tags:person", "((tags:person))"),
    # Without accents, as HAVING compares the words.
    ("tags:maria", "((tags:maría))"),
    # A text of several words: all the words of the tag.
    ("tags:'Pón/Ky'", "((tags:travel tags:xapón tags:kyoto))"),
    # A word that Baloo may split in another way is left out.
    ("tags:brien", "((tags:person tags:pat))"),
    # No tag has it: no file either.
    ("tags:zzz", "rating=11"),
    ("tags:zzz OR width=7", "((rating=11) OR (width=7))"),
    ("rating>=3 tags:kyo", "rating>=3 ((tags:kyoto))"),
    ("tags:a NOT tags:kyo", "((tags:travel) OR (tags:maría) OR (tags:ai) OR "
                            "(tags:pat) OR (tags:comparison))"),
    # A whole tag or level: its words are enough, whatever the others are.
    ("tags='maria callas'", "((tags:maría tags:callas))"),
    ("tags=='María Callas'", "((tags:maría tags:callas))"),
    ("tags=='maría callas'", "rating=11"),
    ("tags=Travel/Xapón/Kyoto", "((tags:travel tags:xapón tags:kyoto))"),
    ("tags=Science_Fiction", "((tags:science tags:fiction))"),
    ("tags=Sci-Fi", "((tags:sci tags:fi))"),
    ("tags=\"Pat O'Brien\"", "((tags:pat))"),
    ("tags='Travel/Xapón'", "rating=11"), ("tags='María C'", "rating=11"),
    # Left to HAVING: the name of a property, and no words to look for.
    ("tags!='María Callas'", ""), ("tags:title", ""), ("tags!:paris", ""), ("NOT tags:paris", ""),
    ("tags:", ""),
])
def test_tags_with(searcher, expression, expected):
    assert narrowed(searcher, expression) == expected


def test_tags_with_is_left_to_having(searcher, monkeypatch):
    # A tag without a word that Baloo surely has as it is.
    monkeypatch.setattr(search_module, "list_tags", lambda: ["Paris", "O'Paris"])
    assert narrowed(searcher, "tags:paris") == ""
    # Too many conditions.
    monkeypatch.setattr(search_module, "list_tags",
                        lambda: [f"paris{number}" for number in range(501)])
    assert narrowed(searcher, "tags:paris") == ""
    # The index cannot be read.
    monkeypatch.setattr(search_module, "list_tags", lambda: None)
    assert narrowed(searcher, "tags:paris") == ""


def test_tags_with_finds_the_aliases(searcher):
    searcher.alias_index = AliasIndex(
        {"Travel/Xapón": (["Land of the Sun"], None)})
    # Its subtags have the alias too.
    assert narrowed(searcher, "tags:sun") == \
        "((tags:travel tags:xapón tags:kyoto))"


def test_a_level_shared_by_many_tags_is_one_condition(searcher, monkeypatch):
    monkeypatch.setattr(search_module, "list_tags", lambda: [
        f"Travel/New York/{place}" for place in range(501)] + ["York New"])
    assert narrowed(searcher, "tags='New York'") == "((tags:new tags:york))"


def test_an_alias_is_looked_for_by_its_tags(searcher, monkeypatch):
    searcher.alias_index = AliasIndex(
        {"Travel/Xapón": (["Land of the Sun"], None)})
    assert narrowed(searcher, "tags='land of the sun'") == \
        "((tags:travel tags:xapón tags:kyoto))"
    # And one of its words, which other tags may have.
    monkeypatch.setattr(search_module, "list_tags", lambda: TAGS + ["Sun/Sea"])
    for op in ("=", "=="):
        assert narrowed(searcher, f"tags{op}Sun") == \
            "((tags:travel tags:xapón tags:kyoto) OR (tags:sun))"


@pytest.mark.parametrize("op", [":", "=", "=="])
def test_tags_with_never_leaves_out_a_file(searcher, op):
    """Baloo has to find every file that the expression accepts."""
    rng = random.Random(1412)
    searcher.alias_index = AliasIndex({"AI": (["Artificial"], None)})

    def baloo_finds(query, tags):
        words = [word for tag in tags
                 for word in re.findall(r"\w+", normalize_text(tag).lower()
                                        .replace("_", " "))]
        return any(
            all(any(word.startswith(normalize_text(term).lower()) for word in words)
                for term in re.findall(r"tags:(\w+)", condition))
            for condition in query.split(" OR ")) and query != "rating=11"

    names = [tag.lower() for tag in TAGS] + ["artificial", "maria callas"]
    for _ in range(300):
        name = rng.choice(names)
        start = rng.randrange(len(name))
        text = name[start:start + rng.randint(1, 8)]
        if op != ":":
            text = rng.choice(rng.choice(TAGS + ["Artificial"]).split("/")
                              + TAGS)
        if not text.strip() or "'" in text:
            continue
        predicate = EvaluateExpression().compile(f"tags{op}'{text}'")
        query = searcher._narrowed_query("", predicate)
        assert query
        for _file in range(20):
            tags = rng.sample(TAGS, rng.randint(1, 3))
            info = {"tags": searcher._with_alias_tags(
                BalooTools._expand_tags(tags))}
            if predicate(info):
                assert baloo_finds(query, tags), (text, query, tags)


# --- One evaluation for each value ----------------------------------------

@pytest.mark.parametrize(("expression", "by_value"), [
    ("tags=AI", True), ("NOT rating>=1", True), ("tags!=Person", True),
    ("tags=", True), ("tags='path'", True), ("rating>=3 OR NOT tags:x", True),
    ("usercomment:x (tags=a OR tags=b)", True),
    ("rating>=3 OR width>7", True), ("tags=a NOT modified>2024-01-01", True),
    ("tags=a type=image", True), ("tags=artist", True), ("width>height", True),
    ("person:clarke", True), ("notaproperty=3", True),
    # They also read the path, which each file has its own.
    ("tags=AI holiday", False), ("tags=filename", False), ("tags!=PATH", False),
    ("NOT holiday", False), ("width>height filename:a", False),
])
def test_expressions_evaluated_once_for_each_value(
        searcher, expression, by_value):
    having_filter = _having_filter(expression)
    assert search_module._FileFilter(searcher, having_filter)._by_value \
        is by_value


@pytest.mark.parametrize("sort", ["auto", "filename"])
def test_files_with_the_same_value_are_evaluated_once(
        searcher, monkeypatch, sort):
    # 1200 files with five values.
    values = [None, b"R4", b"R5", b"R6", b"R7"]
    ratings = [None, 4, 5, 6, 7]
    read, ahead = [], []

    def info(self, item, file_id, needs):
        read.append(file_id)
        rating = ratings[file_id % 5]
        return {"path": item["path"]} | (
            {} if rating is None else {"rating": rating})

    def get_value_keys(file_ids, needs):
        assert needs["xattr"] and not needs["tags"] and not needs["mimetype"]
        ahead.append(len(file_ids))
        return [values[file_id % 5] for file_id in file_ids]

    monkeypatch.setattr(BagheeraSearcher, "_get_item_info", info)
    monkeypatch.setattr(search_module, "get_value_keys", get_value_keys)
    monkeypatch.setattr(search_module._FileFilter, "_LONGEST_READ", 60)
    monkeypatch.setattr(BagheeraSearcher, "_execute_query", lambda self, options: [
        {"id": format(number, "x"), "path": f"/{number:04}"}
        for number in range(1200)])
    results = list(searcher.search("q", {"sort": sort}, {"having": "NOT rating>=6"}))
    assert [int(item["id"], 16) for item in results] == [
        number for number in range(1200) if number % 5 < 3]
    assert read == [0, 1, 2, 3, 4]
    assert ahead == [100, 200, 400, 500]


@pytest.mark.parametrize("repeated", [False, True])
def test_values_that_are_not_repeated_are_no_longer_told(
        searcher, monkeypatch, repeated):
    told, read = [], []

    def info(self, item, file_id, needs):
        read.append(file_id)
        return {"title": f"song {file_id}"}

    def get_value_keys(file_ids, needs):
        told.extend(file_ids)
        return [file_id // 2 if repeated else file_id for file_id in file_ids]

    monkeypatch.setattr(BagheeraSearcher, "_get_item_info", info)
    monkeypatch.setattr(search_module, "get_value_keys", get_value_keys)
    monkeypatch.setattr(search_module._FileFilter, "_LONGEST_READ", 60)
    monkeypatch.setattr(BagheeraSearcher, "_execute_query", lambda self, options: [
        {"id": format(number, "x"), "path": f"/{number}"}
        for number in range(3000)])
    results = list(searcher.search("q", {}, {"having": "NOT title:love"}))
    assert [int(item["id"], 16) for item in results] == list(range(3000))
    assert told == list(range(3000 if repeated else 700))
    assert read == list(range(0, 3000, 2) if repeated else range(3000))


def test_fewer_files_are_read_at_once_when_the_index_is_slow(
        searcher, monkeypatch):
    # The search can be cancelled between them.
    ahead = []

    def get_value_keys(file_ids, needs):
        ahead.append(len(file_ids))
        return [None] * len(file_ids)

    monkeypatch.setattr(search_module, "get_value_keys", get_value_keys)
    monkeypatch.setattr(search_module._FileFilter, "_LONGEST_READ", -1)
    accepts = search_module._FileFilter(searcher, _having_filter("NOT rating>1"))
    files = [{"id": format(number, "x"), "path": "/a"} for number in range(140)]
    assert list(accepts.reading_ahead(files)) == files
    assert ahead == [100, 25, 6, 1, 1, 1, 1, 1, 1, 1, 1, 1]


def test_a_combined_search_reads_ahead_only_the_files_it_evaluates(
        searcher, monkeypatch):
    found = {"a": range(1, 400), "b": range(300, 900), "folder": [1000]}
    ahead = []

    def get_value_keys(file_ids, needs):
        ahead.extend(file_ids)
        return [file_id % 3 for file_id in file_ids]

    monkeypatch.setattr(search_module, "get_value_keys", get_value_keys)
    monkeypatch.setattr(
        BagheeraSearcher, "_get_item_info",
        lambda self, item, file_id, needs: {"rating": file_id % 3})
    monkeypatch.setattr(BagheeraSearcher, "_execute_query", lambda self, options: [
        {"id": format(number, "x"),
         "path": "/photos" if number == 1000 else f"/photos/{number}"}
        for number in found[options["query"]]])
    results = searcher.search("folder", {}, {"subqueries": [
        ("AND", "a", ""), ("AND", "b", "NOT rating=1")]})
    assert sorted(int(item["id"], 16) for item in results) == [
        number for number in range(300, 400) if number % 3 != 1]
    assert sorted(ahead) == list(range(300, 400))


def test_the_files_are_evaluated_one_by_one_when_not_read_ahead(
        searcher, monkeypatch):
    monkeypatch.setattr(
        BagheeraSearcher, "_get_item_info",
        lambda self, item, file_id, needs: {"rating": 5 if file_id < 3 else 1})
    accepts = search_module._FileFilter(searcher, _having_filter("NOT rating<2"))
    assert [accepts({}, file_id) for file_id in range(1, 5)] == [
        True, True, False, False]
