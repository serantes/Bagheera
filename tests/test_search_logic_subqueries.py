"""The logic of SUBQUERY and HAVING clauses, checked against a reference model.

A fake Baloo index of folders and files answers the queries (see FakeIndex);
the reference model combines the result sets as the help documents it:

- The main query selects folders; its HAVING filters those folders.
- Each SUBQUERY searches inside the selected folders (and their
  subfolders); its HAVING filters what it finds.
- The first SUBQUERY starts the result: its AND or OR is ignored, NOT
  (AND NOT, OR NOT) complements it.
- AND intersects, AND NOT (or NOT) subtracts, OR unions, OR NOT unions with
  the complement and OR EXCLUSIVE is the symmetric difference.
- The complement is relative to every file in the selected folders.
- AND and AND NOT take precedence over OR EXCLUSIVE, which takes precedence
  over OR and OR NOT; operators of the same level go left to right.
- Limit and offset apply after combining the results, and every file is
  returned once.
- Repeated HAVING clauses of a search are joined with AND, each one as a
  whole: "HAVING a OR b HAVING c" is "(a OR b) AND c".
- Baloo has no NOT: a query sent to Baloo with NOT is an error.
"""

import importlib
import os
import random
import re

import pytest

from bagheerasearch.core.app import Subquery, parse_query_clauses
from bagheerasearch.core.search_lib.search import (
    BagheeraSearcher, check_baloo_query)

search_module = importlib.import_module("bagheerasearch.core.search_lib.search")

OPERATORS = ["AND", "AND NOT", "OR", "OR NOT", "OR EXCLUSIVE", "NOT"]
FIRST_OPERATORS = ["", *OPERATORS]


# --- Clauses --------------------------------------------------------------

# Texts of queries and HAVING clauses, some with the clause words inside
# quotes or in lowercase, which are not clauses.
QUERY_TEXTS = [
    "kde", "type:Image", 'filename="HAVING SUBQUERY"', "artist=O'Brien",
    "tags='OR EXCLUSIVE'", "having subquery", "a AND b", "(x OR y) z",
    'tags="AND NOT"', "",
]
HAVING_TEXTS = [
    "rating>=3", "NOT tags=AI", 'tags="SUBQUERY"', "width>height OR rating=5",
    "tags='HAVING'", "",
]


def joined(havings):
    havings = [having for having in havings if having]
    if len(havings) > 1:
        return " AND ".join(f"({having})" for having in havings)
    return havings[0] if havings else None


def test_random_clauses_are_split_as_written():
    rng = random.Random(61206)
    for _ in range(2000):
        main_query = rng.choice([text for text in QUERY_TEXTS if text])
        main_havings = rng.sample(HAVING_TEXTS, rng.randint(0, 2))
        subqueries = []
        text = main_query + "".join(f" HAVING {having}" for having in main_havings)
        for index in range(rng.randint(0, 4)):
            operator = rng.choice(FIRST_OPERATORS if index == 0 else ["", *OPERATORS])
            query = rng.choice(QUERY_TEXTS)
            havings = rng.sample(HAVING_TEXTS, rng.randint(0, 2))
            text += f" {operator} SUBQUERY {query}" if operator else f" SUBQUERY {query}"
            text += "".join(f" HAVING {having}" for having in havings)
            subqueries.append(Subquery(operator or "AND", query, joined(havings)))
        expected = (main_query, joined(main_havings), subqueries)
        assert parse_query_clauses(text) == expected, text


# --- A fake Baloo index ---------------------------------------------------

class FakeIndex:
    """Folders and files with words and a rating, searched like Baloo.

    A query is a word (a file has a set of words), "" (every file), or a
    word followed by the rating terms that HAVING sends to Baloo.
    """

    def __init__(self, rng):
        self.folders = ["/f1", "/f2", "/f3", "/f3/sub", "/f4"]
        self.files = {}
        for number in range(40):
            folder = rng.choice(self.folders)
            self.files[f"{folder}/file{number}"] = {
                "id": format(100 + number, "x"),
                "words": {word for word in "abcde" if rng.random() < 0.4},
                "rating": rng.randint(0, 5),
            }
        # The folders are found by these words; they have a rating too.
        self.folder_words = {folder: {word for word in "kl" if rng.random() < 0.6}
                             for folder in self.folders}
        self.folder_rating = {folder: rng.randint(0, 5) for folder in self.folders}
        self.queries = []

    def item(self, path):
        if path in self.folder_words:
            return {"id": format(9000 + self.folders.index(path), "x"), "path": path}
        return {"id": self.files[path]["id"], "path": path}

    def rating(self, file_id):
        for path in self.folders:
            if self.item(path)["id"] == format(file_id, "x"):
                return self.folder_rating[path]
        for info in self.files.values():
            if info["id"] == format(file_id, "x"):
                return info["rating"]
        raise KeyError(file_id)

    def execute(self, options):
        self.queries.append(dict(options))
        query = options.get("query") or ""
        # "(word) rating>=3 rating<5", "rating>=3" or "word".
        conditions = re.findall(r"rating(>=|<=|=|>|<)(\d+)", query)
        word = re.sub(r"\s*rating(?:>=|<=|=|>|<)\d+", "", query).strip()
        if word.startswith("(") and word.endswith(")"):
            word = word[1:-1]

        def rated(rating):
            return all({">=": rating >= int(v), "<=": rating <= int(v),
                        "=": rating == int(v), ">": rating > int(v),
                        "<": rating < int(v)}[op] for op, v in conditions)

        if options.get("type") == "folder":
            return [self.item(path) for path in self.folders
                    if (not word or word in self.folder_words[path])
                    and rated(self.folder_rating[path])]
        # Without a folder (the root folder is none), every file.
        directory = options.get("directory", "").rstrip("/")
        return [self.item(path) for path, info in self.files.items()
                if path.startswith(directory + "/")
                and (not word or word in info["words"])
                and rated(info["rating"])]


@pytest.fixture
def files_are_regular(monkeypatch):
    file_stat = os.stat(__file__)
    monkeypatch.setattr(search_module, "stat_path", lambda path: file_stat)


def searcher_for(index, monkeypatch):
    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda self, path: None)
    monkeypatch.setattr(BagheeraSearcher, "_execute_query",
                        lambda self, options: index.execute(options))
    monkeypatch.setattr(BagheeraSearcher, "_get_item_info",
                        lambda self, item, file_id, needs: {
                            "rating": index.rating(file_id), "path": item["path"]})
    return BagheeraSearcher()


# --- Reference model ------------------------------------------------------

HAVINGS = [None, "rating>=3", "rating<2", "rating!=4", "NOT rating=0",
           "rating>=1 rating<=4", "rating=5 OR rating=0"]


def model_having(having, rating):
    if not having:
        return True
    if isinstance(having, tuple):  # Several clauses: all of them.
        return all(model_having(clause, rating) for clause in having)
    return {
        "rating>=3": rating >= 3, "rating<2": rating < 2,
        "rating!=4": rating != 4, "NOT rating=0": rating != 0,
        "rating>=1 rating<=4": 1 <= rating <= 4,
        "rating=5 OR rating=0": rating in (5, 0),
    }[having]


def model_search(index, main_word, main_having, subqueries):
    """The documented result of a combined search, as a set of paths."""
    folders = [path for path in index.folders
               if main_word in index.folder_words[path]
               and model_having(main_having, index.folder_rating[path])]

    def inside(path):
        return any(path.startswith(folder + "/") for folder in folders)

    universe = {path for path in index.files if inside(path)}
    if not folders:
        return set()

    def result(query, having):
        return {path for path in universe
                if (not query or query in index.files[path]["words"])
                and model_having(having, index.files[path]["rating"])}

    # NOT complements the results of its own subquery ("A OR NOT B AND C"
    # is "A OR ((NOT B) AND C)"); the first AND or OR is ignored.
    terms, operators = [], []
    for position, (operator, query, having) in enumerate(subqueries):
        found = result(query, having)
        if operator.endswith("NOT"):
            found = universe - found
        terms.append(found)
        if position:
            operators.append({"AND": "AND", "AND NOT": "AND", "NOT": "AND",
                              "OR": "OR", "OR NOT": "OR",
                              "OR EXCLUSIVE": "XOR"}[operator])

    # AND before XOR before OR, each level left to right.
    def combine(levels, items, joins):
        if not levels:
            return items[0]
        operator, rest = levels[0], levels[1:]
        groups, current, current_joins = [], [items[0]], []
        for item, join in zip(items[1:], joins):
            if join == operator:
                groups.append(combine(rest, current, current_joins))
                current, current_joins = [item], []
            else:
                current.append(item)
                current_joins.append(join)
        groups.append(combine(rest, current, current_joins))
        value = groups[0]
        for group in groups[1:]:
            value = {"OR": value | group, "XOR": value ^ group}.get(operator) \
                if operator != "AND" else value & group
        return value

    return combine(["OR", "XOR", "AND"], terms, operators)


def random_having(rng):
    if rng.random() < 0.25:
        return tuple(rng.sample(HAVINGS[1:], 2))
    return rng.choice(HAVINGS)


def random_search(rng):
    subqueries = []
    for index in range(rng.randint(1, 5)):
        operator = rng.choice(FIRST_OPERATORS if index == 0 else ["", *OPERATORS])
        subqueries.append((operator or "AND", rng.choice(["", "a", "b", "c", "d", "e"]),
                           random_having(rng)))
    return rng.choice(["k", "l"]), random_having(rng), subqueries


def having_text(having):
    if not having:
        return ""
    clauses = having if isinstance(having, tuple) else (having,)
    return "".join(f" HAVING {clause}" for clause in clauses)


def query_text(main_word, main_having, subqueries):
    text = main_word + having_text(main_having)
    for operator, query, having in subqueries:
        text += f" {operator} SUBQUERY {query}" + having_text(having)
    return text


def test_random_combined_searches_follow_the_model(monkeypatch, files_are_regular):
    rng = random.Random(1206)
    for case in range(400):
        index = FakeIndex(rng)
        searcher = searcher_for(index, monkeypatch)
        main_word, main_having, subqueries = random_search(rng)
        text = query_text(main_word, main_having, subqueries)
        query, having, parsed = parse_query_clauses(text)
        options = {"having": having, "subqueries": parsed, "type": None}
        found = [item["path"] for item in searcher.search(query, {"type": "image"}, options)]

        assert len(found) == len(set(found)), text
        assert set(found) == model_search(index, main_word, main_having, subqueries), text

        # Limit and offset take a slice of the same results.
        offset, limit = rng.randint(0, 5), rng.randint(0, 6)
        searcher.reset_state()
        paged = [item["path"] for item in searcher.search(
            query, {"type": "image"}, dict(options, offset=offset, limit=limit))]
        assert paged == found[offset:offset + limit], text


@pytest.mark.parametrize("operator", OPERATORS)
def test_every_operator_between_two_subqueries(monkeypatch, files_are_regular, operator):
    rng = random.Random(operator)
    for _ in range(50):
        index = FakeIndex(rng)
        searcher = searcher_for(index, monkeypatch)
        subqueries = [("AND", rng.choice("abc"), None), (operator, rng.choice("cde"), None)]
        text = query_text("k", None, subqueries)
        query, having, parsed = parse_query_clauses(text)
        found = {item["path"] for item in searcher.search(
            query, {"type": "image"}, {"having": having, "subqueries": parsed})}
        assert found == model_search(index, "k", None, subqueries), text


@pytest.mark.parametrize("operator", FIRST_OPERATORS)
def test_the_operator_of_the_first_subquery(monkeypatch, files_are_regular, operator):
    rng = random.Random(operator)
    for _ in range(50):
        index = FakeIndex(rng)
        searcher = searcher_for(index, monkeypatch)
        subqueries = [(operator or "AND", rng.choice("abc"), None)]
        text = query_text("k", None, subqueries)
        query, having, parsed = parse_query_clauses(text)
        found = {item["path"] for item in searcher.search(
            query, {"type": "image"}, {"having": having, "subqueries": parsed})}
        assert found == model_search(index, "k", None, subqueries), text


# --- A search without SUBQUERY --------------------------------------------

def test_random_searches_with_having_and_pagination(monkeypatch):
    rng = random.Random(612)
    for _ in range(300):
        index = FakeIndex(rng)
        searcher = searcher_for(index, monkeypatch)
        word, having = rng.choice(["", "a", "b"]), random_having(rng)
        expected = [path for path, info in index.files.items()
                    if (not word or word in info["words"])
                    and model_having(having, info["rating"])]
        query, having_clause, _subqueries = parse_query_clauses(
            (word or "x") + having_text(having))
        options = {"having": having_clause, "offset": rng.randint(0, 5),
                   "limit": rng.choice([None, 0, 1, 3, 100])}
        found = [item["path"] for item in searcher.search(
            word, {"directory": "/"}, options)]
        stop = None if options["limit"] is None else options["offset"] + options["limit"]
        assert found == expected[options["offset"]:stop], (word, having, options)


# --- NOT in the queries sent to Baloo -------------------------------------

@pytest.mark.parametrize("query", [
    "NOT tags=work", "a AND NOT tags=work", "a NOT b", "(NOT a)", "a OR NOT b",
    "type:Image NOT", "tags='x' NOT y",
])
def test_baloo_queries_with_not_are_errors(query):
    with pytest.raises(ValueError, match="HAVING"):
        check_baloo_query(query)


@pytest.mark.parametrize("query", [
    "", None, "not a", "Not a", "NOTES", "ANNOT", "tags=NOTICE", 'filename="NOT"',
    "tags='AND NOT'", "artist=O'Brien b", "NOT.txt", "a-NOT", "tags:NOT_DONE",
])
def test_baloo_queries_without_not_operator(query):
    check_baloo_query(query)


@pytest.mark.parametrize("text", [
    "a AND NOT tags=x", "SUBQUERY MODIFIED TODAY AND NOT tags=x",
    "main NOT SUBQUERY a OR SUBQUERY b NOT c",
])
def test_searches_with_not_for_baloo_fail(monkeypatch, files_are_regular, text):
    index = FakeIndex(random.Random(1))
    searcher = searcher_for(index, monkeypatch)
    query, having, subqueries = parse_query_clauses(text)
    with pytest.raises(ValueError, match="Baloo has no NOT"):
        list(searcher.search(query, {"type": "image"},
                             {"having": having, "subqueries": subqueries}))


@pytest.mark.parametrize("text", [
    "a HAVING NOT tags=x", "main NOT SUBQUERY a", "main SUBQUERY a AND NOT SUBQUERY b",
    "main SUBQUERY a HAVING 'NOT rating=1' OR NOT SUBQUERY b",
])
def test_not_where_bagheera_supports_it(monkeypatch, files_are_regular, text):
    index = FakeIndex(random.Random(1))
    searcher = searcher_for(index, monkeypatch)
    query, having, subqueries = parse_query_clauses(text.replace("'", ""))
    list(searcher.search(query, {"type": "image", "directory": "/"},
                         {"having": having, "subqueries": subqueries}))


# --- Folders written with ~ -----------------------------------------------

@pytest.mark.parametrize("text", ["type:Image", "type:Image HAVING rating>=0", "k SUBQUERY a"])
def test_a_folder_with_a_tilde_is_expanded(monkeypatch, files_are_regular, text):
    """Baloo does not expand ~: a quoted '~/Pictures' found nothing."""
    index = FakeIndex(random.Random(2))
    searcher = searcher_for(index, monkeypatch)
    query, having, subqueries = parse_query_clauses(text)
    list(searcher.search(query, {"directory": "~/Pictures"},
                         {"having": having, "subqueries": subqueries}))
    home = os.path.expanduser("~")
    assert index.queries[0]["directory"] == home + "/Pictures"
