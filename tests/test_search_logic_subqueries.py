"""The logic of SUBQUERY and HAVING clauses, checked against a reference model.

A fake Baloo index of folders and files answers the queries (see FakeIndex);
the reference model combines the result sets as the help documents it:

- The main query selects folders; its HAVING filters those folders.
- Each SUBQUERY searches inside the selected folders (and their
  subfolders); its HAVING filters what it finds. The selected folders are
  not results, though Baloo finds a folder inside itself; a selected
  folder inside another one is.
- The first SUBQUERY starts the result: its AND or OR is ignored, NOT
  (AND NOT, OR NOT) complements it.
- AND intersects, AND NOT (or NOT) subtracts, OR unions, OR NOT unions with
  the complement and OR EXCLUSIVE is the symmetric difference.
- The complement is relative to every file in the selected folders.
- AND and AND NOT take precedence over OR EXCLUSIVE, which takes precedence
  over OR and OR NOT; operators of the same level go left to right.
- The results are sorted by modification time, newest first, unless the
  sort option is "none". Limit and offset apply after combining and
  sorting the results, and every file is returned once.
- Repeated HAVING clauses of a search are joined with AND, each one as a
  whole: "HAVING a OR b HAVING c" is "(a OR b) AND c".
- Baloo has no NOT: a query sent to Baloo with NOT is an error.
"""

import importlib
import os
import random
import re
from operator import eq, ge, gt, le, lt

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

FOLDERS = ["/f1", "/f2", "/f3", "/f3/sub", "/f4"]


def baloo_query(query):
    """Return the function that tells whether Baloo finds a file, by its
    words and its rating: "(word) rating>=3 ((rating<5) OR (rating=5))"."""
    tokens = re.findall(r"[()]|[^\s()]+", query)

    def any_of():
        branches = [all_of()]
        while tokens and tokens[0] == "OR":
            tokens.pop(0)
            branches.append(all_of())
        return lambda words, rating: any(f(words, rating) for f in branches)

    def all_of():
        terms = []
        while tokens and tokens[0] not in ("OR", ")"):
            token = tokens.pop(0)
            if token == "(":
                terms.append(any_of())
                assert tokens.pop(0) == ")", query
            else:
                terms.append(term(token))
        return lambda words, rating: all(f(words, rating) for f in terms)

    def term(token):
        match = re.fullmatch(r"rating(>=|<=|=|>|<)(\d+)", token)
        if match is None:
            return lambda words, rating: token in words
        compare = {">=": ge, "<=": le, "=": eq,
                   ">": gt, "<": lt}[match[1]]
        return lambda words, rating: compare(rating, int(match[2]))

    accepts = any_of()
    assert not tokens, query
    return accepts


class FakeIndex:
    """Folders and files with words and a rating, searched like Baloo.

    A query is a word (a file has a set of words), "" (every file), or a
    word followed by the rating terms that HAVING sends to Baloo, which may
    be joined by OR in parentheses (see baloo_query). Without a
    type, the folders are found too, and a folder is inside itself; an
    empty query without a type finds nothing outside a folder. A limit
    keeps the first results.
    """

    def __init__(self, rng, folders=None):
        self.folders = folders or FOLDERS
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
        accepts = baloo_query(query)

        if not query.strip() and not options.get("type") and \
                not options.get("directory"):
            return []
        # Without a folder (the root folder is none), every file.
        directory = options.get("directory", "").rstrip("/")
        limit = options.get("limit") or None
        if options.get("type") == "folder":
            return [self.item(path) for path in self.folders
                    if (path == directory or path.startswith(directory + "/"))
                    and accepts(self.folder_words[path],
                                self.folder_rating[path])][:limit]
        found = []
        if not options.get("type"):
            found = [self.item(path) for path in self.folders
                     if (path == directory or path.startswith(directory + "/"))
                     and accepts(self.folder_words[path],
                                 self.folder_rating[path])]
        return (found + [self.item(path) for path, info in self.files.items()
                         if path.startswith(directory + "/")
                         and accepts(info["words"], info["rating"])])[:limit]

    def words(self, path):
        if path in self.folder_words:
            return self.folder_words[path]
        return self.files[path]["words"]

    def path_rating(self, path):
        if path in self.folder_rating:
            return self.folder_rating[path]
        return self.files[path]["rating"]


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


def model_search(index, main_word, main_having, subqueries, typed=True):
    """The documented result of a combined search, as a set of paths.

    With typed, the subqueries look for files (a type other than folder);
    without it, for the folders too.
    """
    folders = [path for path in index.folders
               if main_word in index.folder_words[path]
               and model_having(main_having, index.folder_rating[path])]

    def inside(path):
        return any(path.startswith(folder + "/") for folder in folders)

    universe = {path for path in index.files if inside(path)}
    if not typed:
        universe |= {path for path in index.folders if inside(path)}
    if not folders:
        return set()

    def result(query, having):
        return {path for path in universe
                if (not query or query in index.words(path))
                and model_having(having, index.path_rating(path))}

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


def modification_times(index, rng, monkeypatch):
    """Give every file and folder a different modification time."""
    ids = [int(index.item(path)["id"], 16) for path in [*index.folders, *index.files]]
    times = dict(zip(ids, rng.sample(range(10 ** 6), len(ids))))
    read = []
    monkeypatch.setattr(search_module, "get_mtimes", lambda file_ids: [
        read.append(file_id) or times[file_id] for file_id in file_ids])
    return lambda path: times[int(index.item(path)["id"], 16)], read


def test_random_combined_searches_follow_the_model(monkeypatch, files_are_regular):
    rng = random.Random(1206)
    for case in range(400):
        # A subquery asked once for many folders, in the main directory or
        # outside it, finds the same files, and so does one asked by folder
        # when that query finds too many (see _MANY_FOLDERS).
        knobs = random.Random(case)
        monkeypatch.setattr(search_module, "_MANY_FOLDERS", knobs.choice([1, 2, 16]))
        monkeypatch.setattr(search_module, "_MANY_FOLDERS_IN_DIRECTORY",
                            knobs.choice([1, 3, 256]))
        monkeypatch.setattr(search_module, "_PROBE_RESULTS_PER_FOLDER",
                            knobs.choice([1, 4, 100]))
        root = knobs.choice(["", "/lib"])
        index = FakeIndex(rng, folders=[root + path for path in FOLDERS])
        searcher = searcher_for(index, monkeypatch)
        modified, read = modification_times(index, rng, monkeypatch)
        typed = rng.random() < 0.7
        main = {"type": "image"} if typed else {}
        by_date = rng.random() < 0.7
        if not by_date:
            main["sort"] = "none"
        main_word, main_having, subqueries = random_search(rng)
        if root and knobs.random() < 0.7:
            main["directory"] = root
        text = query_text(main_word, main_having, subqueries)
        query, having, parsed = parse_query_clauses(text)
        # A search that is not cancelled finds the same files.
        options = {"having": having, "subqueries": parsed,
                   "cancelled": lambda: False}
        found = [item["path"] for item in searcher.search(query, main, options)]

        assert len(found) == len(set(found)), text
        expected = model_search(index, main_word, main_having, subqueries, typed)
        assert set(found) == expected, text
        if by_date:
            assert found == sorted(expected, key=modified, reverse=True), text
        else:
            assert not read, text

        # Limit and offset take a slice of the same results.
        offset, limit = rng.randint(0, 5), rng.randint(0, 6)
        searcher.reset_state()
        paged = [item["path"] for item in searcher.search(
            query, main, dict(options, offset=offset, limit=limit))]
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


# --- The work of a combined search ----------------------------------------

@pytest.mark.parametrize(("paths", "expected"), [
    (["/a", "/a/b", "/ab", "/a b/c", "/a b"], ["/a", "/ab", "/a b"]),
    (["/a/b/c", "/x/y", "/a"], ["/x/y", "/a"]),
    (["/a/", "/a/b", "/c/d/", "/c/d/e/"], ["/a/", "/c/d/"]),
    (["/a", "/b", "/a"], ["/a", "/b"]),
    (["/a", "/", "/b/c"], ["/"]),
    ([], []),
])
def test_the_outermost_folders_keep_their_order(paths, expected):
    assert search_module._outermost_folders(paths) == expected


def combined(searcher, text, main=None, **search_opts):
    query, having, subqueries = parse_query_clauses(text)
    options = {"having": having, "subqueries": subqueries, **search_opts}
    return [item["path"] for item in searcher.search(
        query, {"type": "image"} if main is None else main, options)]


def item_queries(index):
    """The queries of the subqueries (not the one selecting folders)."""
    return [query for query in index.queries if query.get("type") != "folder"]


@pytest.mark.parametrize(("text", "subqueries"), [
    ("zzz SUBQUERY a HAVING rating>>3", None),
    ("k SUBQUERY a HAVING rating>>3", None),
    ("zzz HAVING rating>>3 SUBQUERY a", None),
    ("zzz", [Subquery("AND", "a", None), Subquery("XOR", "b", None)]),
    ("k", [Subquery("AND", "a", None), Subquery("XOR", "b", None)]),
])
def test_errors_come_before_any_query(monkeypatch, text, subqueries):
    """A wrong HAVING or operator was an error only when the main query
    found folders, and after searching them."""
    index = FakeIndex(random.Random(3))
    searcher = searcher_for(index, monkeypatch)
    query, having, parsed = parse_query_clauses(text)
    with pytest.raises(ValueError):
        list(searcher.search(query, {"type": "image"},
                             {"having": having, "subqueries": subqueries or parsed}))
    assert index.queries == []


@pytest.mark.parametrize("limit", [0, -1])
def test_no_results_asked_is_no_query(monkeypatch, limit):
    index = FakeIndex(random.Random(4))
    searcher = searcher_for(index, monkeypatch)
    assert combined(searcher, "k SUBQUERY a OR NOT SUBQUERY b", limit=limit) == []
    assert index.queries == []


def test_a_negative_offset_is_no_offset(monkeypatch, files_are_regular):
    index = FakeIndex(random.Random(5))
    searcher = searcher_for(index, monkeypatch)
    every = combined(searcher, "k SUBQUERY")
    assert every
    searcher.reset_state()
    assert combined(searcher, "k SUBQUERY", offset=-1, limit=3) == every[:3]


def test_the_options_of_a_library_caller_need_no_having(monkeypatch, files_are_regular):
    index = FakeIndex(random.Random(6))
    searcher = searcher_for(index, monkeypatch)
    found = [item["path"] for item in searcher.search(
        "k", {"type": "image"}, {"subqueries": [Subquery("AND", "a", None)]})]
    assert set(found) == model_search(index, "k", None, [("AND", "a", None)])


@pytest.mark.parametrize(("text", "universe"), [
    ("k NOT SUBQUERY a AND SUBQUERY b", False),
    ("k SUBQUERY a AND NOT SUBQUERY b", False),
    ("k SUBQUERY a OR NOT SUBQUERY b AND SUBQUERY c", False),
    ("k NOT SUBQUERY a", True),
    ("k SUBQUERY a OR NOT SUBQUERY b", True),
    ("k NOT SUBQUERY a AND NOT SUBQUERY b", True),
])
def test_the_universe_is_read_only_when_needed(monkeypatch, files_are_regular, text, universe):
    """A complement joined with AND to other results is a difference:
    "NOT SUBQUERY a AND SUBQUERY b" is b - a, without reading every file."""
    index = FakeIndex(random.Random(7))
    searcher = searcher_for(index, monkeypatch)
    _query, _having, parsed = parse_query_clauses(text)
    found = combined(searcher, text)
    assert set(found) == model_search(
        index, "k", None, [(operator, query, having) for operator, query, having in parsed])
    assert any(query["query"] == "" for query in item_queries(index)) == universe


def test_each_subquery_is_searched_once(monkeypatch, files_are_regular):
    """An empty subquery without HAVING is the universe already."""
    index = FakeIndex(random.Random(8))
    searcher = searcher_for(index, monkeypatch)
    combined(searcher, "k SUBQUERY a OR SUBQUERY a AND NOT SUBQUERY OR NOT SUBQUERY b")
    folders = {query["directory"] for query in item_queries(index)}
    searched = [query["query"] for query in item_queries(index)]
    assert sorted(searched) == sorted(["a", "", "b"] * len(folders))


def test_baloo_does_not_sort_the_queries(monkeypatch, files_are_regular):
    """The results are sorted once, at the end."""
    index = FakeIndex(random.Random(9))
    searcher = searcher_for(index, monkeypatch)
    combined(searcher, "k SUBQUERY a OR NOT SUBQUERY b", main={"type": "image", "sort": "auto"})
    assert index.queries and all(query["sort"] == "none" for query in index.queries)


@pytest.mark.parametrize(("words", "results", "not_results"), [
    # /f3 holds /f3/sub: /f3/sub is inside it.
    ({"/f3": {"k"}, "/f3/sub": {"k"}}, {"/f3/sub"}, {"/f3"}),
    ({"/f3/sub": {"k"}}, set(), {"/f3", "/f3/sub"}),
    ({"/f3": {"k"}}, {"/f3/sub"}, {"/f3"}),
])
def test_the_selected_folders_are_not_results(monkeypatch, words, results, not_results):
    """Baloo finds a folder inside itself: an empty subquery without a type
    found the folders that the main query selected."""
    index = FakeIndex(random.Random(10))
    index.folder_words = {path: words.get(path, set()) for path in index.folders}
    searcher = searcher_for(index, monkeypatch)
    for text in ("k SUBQUERY", "k NOT SUBQUERY zzz", "k SUBQUERY zzz OR NOT SUBQUERY zzz"):
        searcher.reset_state()
        found = set(combined(searcher, text, main={}))
        assert results <= found, text
        assert not found & not_results, text
        assert found == model_search(index, "k", None, [
            (operator, query, having)
            for operator, query, having in parse_query_clauses(text)[2]], typed=False)


def test_only_the_results_shown_are_checked(monkeypatch):
    """A stat of every file found took long on slow mounts."""
    index = FakeIndex(random.Random(11))
    searcher = searcher_for(index, monkeypatch)
    file_stat = os.stat(__file__)
    checked = []
    monkeypatch.setattr(search_module, "stat_path",
                        lambda path: checked.append(path) or file_stat)
    found = combined(searcher, "k SUBQUERY OR NOT SUBQUERY a", offset=2, limit=3)
    assert len(found) == 3
    assert len(checked) == 5


def test_a_path_that_cannot_be_checked_is_kept(monkeypatch, files_are_regular):
    """A file without permission stopped the whole search; a file that is
    gone and a directory are not results."""
    index = FakeIndex(random.Random(12))
    searcher = searcher_for(index, monkeypatch)
    every = combined(searcher, "k SUBQUERY", main={"type": "image", "sort": "none"})
    assert len(every) >= 4
    file_stat = os.stat(__file__)
    folder_stat = os.stat(os.path.dirname(__file__))
    errors = {every[0]: PermissionError(13, "Permission denied"),
              every[1]: OSError(116, "Stale file handle"),
              every[2]: FileNotFoundError(2, "No such file or directory"),
              every[3]: NotADirectoryError(20, "Not a directory")}

    def stat(path):
        if path in errors:
            raise errors[path]
        return folder_stat if path == every[-1] else file_stat
    monkeypatch.setattr(search_module, "stat_path", stat)
    searcher.reset_state()
    found = combined(searcher, "k SUBQUERY", main={"type": "image", "sort": "none"})
    assert found == every[:2] + every[4:-1]


# --- HAVING only where it can change the result ---------------------------

# Not narrowed: Baloo returns every file of the word, and HAVING reads each.
KEEP = "rating!=4"
ALSO = "NOT rating=0"


def evaluations(index, monkeypatch):
    """Record the paths of the files whose data HAVING reads."""
    evaluated = []

    def item_info(self, item, file_id, needs):
        evaluated.append(item["path"])
        return {"rating": index.rating(file_id), "path": item["path"]}
    monkeypatch.setattr(BagheeraSearcher, "_get_item_info", item_info)
    return evaluated


def files_with(index, word, having=None):
    """The files of a word inside the folders of "k" that pass a HAVING."""
    folders = [path for path in index.folders if "k" in index.folder_words[path]]
    return {path for path, info in index.files.items()
            if any(path.startswith(folder + "/") for folder in folders)
            and word in info["words"] and model_having(having, info["rating"])}


def test_having_reads_only_the_files_left_by_the_other_subqueries(
        monkeypatch, files_are_regular):
    """In "SUBQUERY a AND SUBQUERY b HAVING x", x is evaluated only on the
    files of b that are in a."""
    index = FakeIndex(random.Random(13))
    searcher = searcher_for(index, monkeypatch)
    evaluated = evaluations(index, monkeypatch)
    found = combined(searcher, f"k SUBQUERY a AND SUBQUERY b HAVING {KEEP}")
    assert set(found) == files_with(index, "a") & files_with(index, "b", KEEP)
    assert sorted(evaluated) == sorted(files_with(index, "a") & files_with(index, "b"))
    assert len(evaluated) < len(files_with(index, "b"))


def test_a_subquery_without_having_gives_the_candidates(monkeypatch, files_are_regular):
    """The order of the subqueries does not matter: "SUBQUERY a HAVING x AND
    SUBQUERY b" evaluates x only on the files of a that are in b."""
    index = FakeIndex(random.Random(13))
    searcher = searcher_for(index, monkeypatch)
    evaluated = evaluations(index, monkeypatch)
    found = combined(searcher, f"k SUBQUERY a HAVING {KEEP} AND SUBQUERY b")
    assert set(found) == files_with(index, "a", KEEP) & files_with(index, "b")
    assert sorted(evaluated) == sorted(files_with(index, "a") & files_with(index, "b"))


def test_a_subtracted_having_reads_only_the_files_left(monkeypatch, files_are_regular):
    index = FakeIndex(random.Random(13))
    searcher = searcher_for(index, monkeypatch)
    evaluated = evaluations(index, monkeypatch)
    found = combined(searcher, f"k SUBQUERY a HAVING {KEEP} AND NOT SUBQUERY b HAVING {ALSO}")
    left = files_with(index, "a", KEEP)
    assert set(found) == left - files_with(index, "b", ALSO)
    assert sorted(evaluated) == sorted(
        list(files_with(index, "a")) + list(left & files_with(index, "b")))


def test_a_shared_having_reads_each_file_once(monkeypatch, files_are_regular):
    index = FakeIndex(random.Random(13))
    searcher = searcher_for(index, monkeypatch)
    evaluated = evaluations(index, monkeypatch)
    found = combined(searcher, f"k SUBQUERY a HAVING {KEEP} OR SUBQUERY b HAVING {KEEP}")
    assert set(found) == files_with(index, "a", KEEP) | files_with(index, "b", KEEP)
    assert sorted(evaluated) == sorted(files_with(index, "a") | files_with(index, "b"))


def test_an_empty_run_reads_no_file(monkeypatch, files_are_regular):
    index = FakeIndex(random.Random(13))
    searcher = searcher_for(index, monkeypatch)
    evaluated = evaluations(index, monkeypatch)
    assert combined(searcher, f"k SUBQUERY zzz AND SUBQUERY a HAVING {KEEP} "
                              f"AND NOT SUBQUERY b HAVING {ALSO}") == []
    assert evaluated == []


def test_baloo_searches_in_the_order_of_the_subqueries(monkeypatch, files_are_regular):
    """Whatever files HAVING reads first, the results keep the order in which
    Baloo found them, with --sort none."""
    index = FakeIndex(random.Random(13))
    searcher = searcher_for(index, monkeypatch)
    text = f"k NOT SUBQUERY a AND SUBQUERY b HAVING {KEEP} OR NOT SUBQUERY c"
    found = combined(searcher, text, main={"type": "image", "sort": "none"})
    queries = item_queries(index)
    folders = list(dict.fromkeys(query["directory"] for query in queries))
    assert [query["query"] for query in queries] == [
        word for word in ["a", "b", "c", ""] for _folder in folders]
    first_found = list(dict.fromkeys(
        item["path"] for query in queries for item in index.execute(query)))
    assert found == [path for path in first_found if path in set(found)]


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
            word, {"directory": "/", "type": "image"}, options)]
        stop = None if options["limit"] is None else options["offset"] + options["limit"]
        assert found == expected[options["offset"]:stop], (word, having, options)


# --- An empty main query in an indexed folder -----------------------------

@pytest.mark.parametrize("text", [
    "SUBQUERY a OR NOT SUBQUERY b", "SUBQUERY", f"NOT SUBQUERY c HAVING {KEEP}",
])
@pytest.mark.parametrize("main", [{}, {"type": "image"}])
def test_an_empty_main_query_searches_the_folder_itself(
        monkeypatch, files_are_regular, text, main):
    """A query for its folders read thousands, which came down to the folder
    itself."""
    index = FakeIndex(random.Random(14))
    searcher = searcher_for(index, monkeypatch)
    # A main query that selects every folder.
    index.folder_words = {path: {"k"} for path in index.folders}
    main = dict(main, directory="/f3")
    expected = combined(searcher, f"k {text}", main=main)
    assert index.queries[0]["type"] == "folder"

    index.queries.clear()
    searcher.reset_state()
    assert combined(searcher, text, main=main) == expected
    assert index.queries and all(query.get("type") != "folder" for query in index.queries)
    assert all(query["directory"] == "/f3" for query in index.queries)
    # The folder is not a result; the folder inside it is.
    if not main.get("type") and text == "SUBQUERY":
        assert "/f3" not in expected and "/f3/sub" in expected


@pytest.mark.parametrize("main", [{}, {"type": "image"}])
def test_the_loose_files_of_a_root_folder_are_found(monkeypatch, files_are_regular, main):
    """Baloo keeps an indexed root folder, or a mount point, without a type:
    a query for the folders does not find it, and its files were lost."""
    index = FakeIndex(random.Random(14), folders=["/root/a", "/root/b"])
    index.files["/root/loose"] = {"id": format(99, "x"), "words": {"a"}, "rating": 3}
    searcher = searcher_for(index, monkeypatch)
    found = combined(searcher, "SUBQUERY a", main=dict(main, directory="/root"))
    assert "/root/loose" in found
    assert set(found) - set(index.folders) == {
        path for path, info in index.files.items() if "a" in info["words"]}


@pytest.mark.parametrize(("text", "main", "folders"), [
    ("SUBQUERY a", {}, [None]),
    ("SUBQUERY", {"type": "image"}, [None]),
    ("SUBQUERY a AND NOT SUBQUERY b", {}, [None, None]),
    # Baloo finds nothing for an empty query without a type nor a folder.
    ("SUBQUERY", {}, ["/f", "/g"]),
    ("SUBQUERY a OR NOT SUBQUERY b", {}, [None, None, "/f", "/g"]),
])
def test_an_empty_main_query_without_a_folder_searches_everywhere(
        monkeypatch, files_are_regular, text, main, folders):
    index = FakeIndex(random.Random(16), folders=["/f/1", "/f/2", "/g/1"])
    index.files["/f/loose"] = {"id": format(99, "x"), "words": {"a", "b"}, "rating": 3}
    searcher = searcher_for(index, monkeypatch)
    monkeypatch.setattr(search_module, "top_folders", lambda: ["/f", "/g"])
    found = {path for path in combined(searcher, text, main=main) if path in index.files}
    every = set(index.files)
    a, b = ({path for path in every if word in index.files[path]["words"]}
            for word in "ab")
    assert found == {
        "SUBQUERY a": a, "SUBQUERY": every, "SUBQUERY a AND NOT SUBQUERY b": a - b,
        "SUBQUERY a OR NOT SUBQUERY b": a | (every - b)}[text]
    assert [query.get("directory") for query in index.queries] == folders


@pytest.mark.parametrize(("text", "main"), [
    # A main query or its HAVING select some folders only.
    ("k SUBQUERY a", {"directory": "/f3"}),
    (f"HAVING {KEEP} SUBQUERY a", {"directory": "/f3"}),
    # The index cannot be read (see _isolate_baloo_index).
    ("SUBQUERY a", {}),
])
def test_the_folders_are_found_by_a_query_otherwise(monkeypatch, files_are_regular, text, main):
    index = FakeIndex(random.Random(14))
    searcher = searcher_for(index, monkeypatch)
    combined(searcher, text, main=main)
    assert index.queries[0]["type"] == "folder"


# --- Many selected folders ------------------------------------------------

def many_folders(count=20):
    """A fake index with many folders that "k" selects, and one more
    beside them whose name starts with the name of one of them."""
    folders = [f"/lib/m{number}" for number in range(count)]
    index = FakeIndex(random.Random(15), folders=[*folders, "/lib/m1extra"])
    index.folder_words = {path: {"k"} for path in folders}
    index.folder_words["/lib/m1extra"] = set()
    index.files["/lib/m1extra/file99"] = {"id": format(99, "x"), "words": set("abcde"),
                                          "rating": 3}
    return index, folders


def model_of(index, text, typed):
    return model_search(index, "k", None, list(parse_query_clauses(text)[2]), typed)


@pytest.mark.parametrize(("text", "main", "queries"), [
    ("k SUBQUERY a", {"type": "image"}, 1),
    ("k SUBQUERY a OR NOT SUBQUERY b HAVING rating>=3", {"type": "image"}, 3),
    # HAVING gives Baloo a query that finds something outside a folder.
    ("k SUBQUERY HAVING rating<2", {}, 1),
    ("k SUBQUERY a AND NOT SUBQUERY b", {}, 2),
    # Baloo walks the whole main directory: outside it costs less.
    ("k SUBQUERY a", {"type": "image", "directory": "/lib"}, 1),
])
def test_many_folders_are_searched_by_one_query_per_subquery(
        monkeypatch, files_are_regular, text, main, queries):
    """A query by folder cost Baloo half a millisecond: thousands of
    folders took seconds."""
    index, folders = many_folders()
    searcher = searcher_for(index, monkeypatch)
    found = combined(searcher, text, main=main)
    assert set(found) == model_of(index, text, typed=bool(main.get("type")))
    assert "/lib/m1extra/file99" not in found
    assert len(item_queries(index)) == queries
    assert all("directory" not in query and query["limit"] == 50 * len(folders)
               for query in item_queries(index))


def test_a_query_that_finds_too_many_is_asked_by_folder(monkeypatch, files_are_regular):
    index, folders = many_folders()
    searcher = searcher_for(index, monkeypatch)
    monkeypatch.setattr(search_module, "_PROBE_RESULTS_PER_FOLDER", 1)
    found = combined(searcher, "k SUBQUERY")
    assert set(found) == model_of(index, "k SUBQUERY", typed=True)
    first, *by_folder = item_queries(index)
    assert "directory" not in first and first["limit"] == len(folders)
    assert [query["directory"] for query in by_folder] == folders
    assert not any("limit" in query for query in by_folder)


@pytest.mark.parametrize(("directory", "many", "one_query"), [
    # Baloo finds nothing for an empty query without a type outside a folder.
    (None, 1, False),
    ("/lib", 20, True),
    # Baloo walks the whole folder: worth it with more folders only.
    ("/lib", 21, False),
])
def test_an_empty_query_without_a_type_is_asked_in_the_directory(
        monkeypatch, files_are_regular, directory, many, one_query):
    index, folders = many_folders()
    searcher = searcher_for(index, monkeypatch)
    monkeypatch.setattr(search_module, "_MANY_FOLDERS_IN_DIRECTORY", many)
    main = {"directory": directory} if directory else {}
    found = combined(searcher, "k SUBQUERY", main=main)
    assert set(found) == model_of(index, "k SUBQUERY", typed=False)
    queries = item_queries(index)
    if one_query:
        assert [(query["directory"], query["limit"]) for query in queries] == \
            [("/lib", 50 * len(folders))]
    else:
        assert [query["directory"] for query in queries] == folders


def test_a_cancelled_search_does_not_ask_the_query_of_many_folders(
        monkeypatch, files_are_regular):
    index, _folders = many_folders()
    searcher = searcher_for(index, monkeypatch)
    assert combined(searcher, "k SUBQUERY a", cancelled=lambda: len(index.queries) >= 1) == []
    assert item_queries(index) == []


@pytest.mark.parametrize(("folders", "path", "inside"), [
    (["/a/b"], "/a/b", True),
    (["/a/b"], "/a/b/c/d.jpg", True),
    (["/a/b/"], "/a/b/c", True),
    (["/a/b"], "/a/bc/d.jpg", False),
    (["/a/b"], "/a", False),
    (["/a/b", "/x"], "/x/y/z", True),
    (["/"], "/a/b", True),
    ([], "/a/b", False),
])
def test_a_path_is_inside_the_folders_that_hold_it(folders, path, inside):
    is_inside = search_module._inside_folders(folders)
    # A second time, with the answer kept for its parent folder.
    assert is_inside(path) == inside and is_inside(path) == inside


# --- Cancelling a search -------------------------------------------------

def test_a_cancelled_combined_search_sends_no_more_queries(monkeypatch, files_are_regular):
    """The results of SUBQUERY are known only after every query: a search
    cancelled in the graphical interface went on until the end."""
    index = FakeIndex(random.Random(13))
    searcher = searcher_for(index, monkeypatch)
    found = combined(searcher, "k SUBQUERY a OR NOT SUBQUERY b",
                     cancelled=lambda: len(index.queries) >= 2)
    assert found == []
    assert len(index.queries) == 2


@pytest.mark.parametrize("text", [
    f"k SUBQUERY a HAVING {KEEP} OR SUBQUERY b",
    f"k HAVING {KEEP} SUBQUERY a",
])
def test_a_cancelled_combined_search_reads_no_more_files(monkeypatch, files_are_regular, text):
    index = FakeIndex(random.Random(13))
    searcher = searcher_for(index, monkeypatch)
    evaluated = evaluations(index, monkeypatch)
    assert combined(searcher, text, cancelled=lambda: len(evaluated) >= 3) == []
    assert len(evaluated) == 3


def test_a_cancelled_search_without_subqueries_reads_no_more_files(monkeypatch):
    index = FakeIndex(random.Random(13))
    searcher = searcher_for(index, monkeypatch)
    evaluated = evaluations(index, monkeypatch)
    query, having, _subqueries = parse_query_clauses(f"a HAVING {KEEP}")
    list(searcher.search(query, {"type": "image"}, {
        "having": having, "cancelled": lambda: len(evaluated) >= 3}))
    assert len(evaluated) == 3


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
