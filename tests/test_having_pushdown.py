"""HAVING conditions that Baloo looks for itself to narrow the files."""
import importlib
import stat
from types import SimpleNamespace

import pytest

from bagheerasearch.core.search_lib.search import (
    BagheeraSearcher, EvaluateExpression, _baloo_exact, _baloo_terms)
from bagheerasearch.tools.alias_tools import AliasIndex

# The package exports a function called search too.
search_module = importlib.import_module("bagheerasearch.core.search_lib.search")


def terms_of(expression):
    return [term for _key, _value, term in
            _baloo_terms(EvaluateExpression().compile(expression))]


@pytest.mark.parametrize(("expression", "expected"), [
    ("rating>=3", ["rating>=3"]),
    ("width > 3000", ["width>3000"]),
    ("height<=512", ["height<=512"]),
    ("rating==10", ["rating=10"]),
    ("rating='4'", ["rating=4"]),
    # Baloo compares dates with the start of the day: a day more each side.
    ("modified>=2025-01-01", ["modified>=2024-12-31"]),
    ("modified>2025-01-01", ["modified>=2024-12-31"]),
    ("modified<=2023-12-31", ["modified<2024-01-02"]),
    ("modified<2024-03-01", ["modified<2024-03-03"]),
    ("modified=2024-02-28", ["modified>=2024-02-27 modified<2024-03-01"]),
    ("tags=AI", ["tags:AI"]),
    ("tags==Korean", ["tags:Korean"]),
    ("tags='María'", ["tags:María"]),
    ("tags=AI rating>=8", ["tags:AI", "rating>=8"]),
    ("tags=AI AND (width>2000 rating>4)", ["tags:AI", "width>2000", "rating>4"]),
    ("mimetype=png", ["mimetype=png"]),
    ("mimetype=='JPEG' width>9", ["mimetype=JPEG", "width>9"]),
    ("mimetype=image/jpeg", ["mimetype=image mimetype=jpeg"]),
    ("mimetype='application/epub+zip'",
     ["mimetype=application mimetype=epub mimetype=zip"]),
    # Baloo finds the start of a word with three letters.
    ("mimetype:image/jpe", ["mimetype=image mimetype:jpe"]),
    ("mimetype:image/jp", ["mimetype=image"]),
    ("rating:5", ["rating=5"]),
    ("width:01920", ["width=1920"]),
    ("releaseYear>=1990", ["releaseyear>=1990"]),
    ("duration<60 channels=2", ["duration<60", "channels=2"]),
    # A text, by its words: Baloo may miss a phrase. Only those that it
    # splits as HAVING does.
    ('model="NIKON D90"', ["model=nikon model=d90"]),
    ("title==Rock_n_Roll", ["title=rock title=n title=roll"]),
    ("title='Café 東京'", ["title=café"]),
    ('filename="Beach day.jpg"', ['filename="Beach day.jpg"']),
    ("type=Image", ["type:Image"]),
    ("type:audio", ["type:audio"]),
])
def test_conditions_baloo_can_look_for(expression, expected):
    assert terms_of(expression) == expected


@pytest.mark.parametrize("expression", [
    # Baloo does not find the files without a tag (nor parts of words: see
    # test_tags_with for "tags:AI").
    "tags!=AI", "tags!:AI", "tags=",
    # An unquoted name of a property compares the two properties.
    "tags=width", "width > height",
    # Baloo finds nothing for a number that does not fit in 64 bits.
    "rating<9223372036854775808", "width<99999999999999999999",
    # Not a number or a date.
    "rating>=3.5", "modified>=yesterday", "width!=100", "modified>2024-13-45",
    # Other properties, OR and NOT.
    "changed>=2025-01-01", "mimetype!=image/jpeg", "filename:holiday",
    # A part of a text, a number written as a text, no letters, words that
    # Baloo splits its own way and the names HAVING sees in the entities.
    "title:Rock", "title!=Rock", "title=7", "title='...'", "title=東京",
    "filename='...'", "filename='a\"b'", "artist='María Pérez'",
    # Not one of the types.
    "type=Imag", "type:ima", "type!=Image",
    # The type of the files without one in the index, a part of a word, a
    # number (which also equals 007) and the name of a property.
    "mimetype=Unknown", "mimetype:jp", "mimetype!=png", "mimetype=7",
    "mimetype=title",
    "NOT tags=AI", "NOT rating>=3", "NOT (tags=AI OR rating>=3)",
    # An OR with a condition that Baloo cannot look for.
    "tags=AI OR filename:AI", "rating>=3 OR NOT tags=AI", "width=7 OR holiday",
])
def test_conditions_left_to_the_having_filter(expression):
    assert terms_of(expression) == []


@pytest.mark.parametrize("expression", [
    "tags:AI", "tags='Mayor issues'", "tags==AI/AIg", "tags=Mayor_issues",
    "tags=Sci-Fi",
    # Baloo writes this word as three characters, and one is not a letter.
    "tags=½",
])
def test_conditions_on_the_tags_of_the_index(expression):
    # Several words, a part of one or other characters: not how Baloo splits
    # the tags (see test_tags_with).
    assert terms_of(expression) == [None]


def test_numbers_are_never_property_names():
    # get_info keeps an unknown property under its number: "width>100" must
    # compare with 100, not with a property called "100".
    predicate = EvaluateExpression().compile("width>100")
    assert predicate({"width": 200, "100": 500})
    assert not predicate({"width": 50, "100": 10})


@pytest.fixture
def searcher(monkeypatch):
    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper",
                        lambda self, path: None)
    return BagheeraSearcher()


def test_narrowed_query_adds_the_terms_to_the_query(searcher):
    predicate = EvaluateExpression().compile("tags=AI rating>=3")
    assert searcher._narrowed_query("type:Image OR 2024", predicate) == \
        "(type:Image OR 2024) tags:AI rating>=3"
    assert searcher._narrowed_query("", predicate) == "tags:AI rating>=3"
    assert searcher._narrowed_query("main", None) == "main"


@pytest.mark.parametrize(("expression", "expected"), [
    ("width<200 OR height=77", "((width<200) OR (height=77))"),
    ("tags=AI OR tags=IA OR rating>=3",
     "((tags:AI) OR (tags:IA) OR (rating>=3))"),
    # AND binds tighter, and a date is two terms.
    ("tags=AI rating>=3 OR modified=2024-02-28",
     "((tags:AI rating>=3) OR (modified>=2024-02-27 modified<2024-03-01))"),
    ("rating>=3 (width=7 OR height=7)",
     "rating>=3 ((width=7) OR (height=7))"),
    ("width=7 OR height=7 AND (rating=1 OR rating=2)",
     "((width=7) OR (height=7 ((rating=1) OR (rating=2))))"),
    # One term is enough for each condition; the rest is for HAVING.
    ("width=7 filename:x OR height=7", "((width=7) OR (height=7))"),
    # The terms outside an OR that Baloo cannot look for.
    ("rating>=3 (tags:AI OR width=7)", "rating>=3"),
])
def test_conditions_joined_by_or(searcher, expression, expected):
    predicate = EvaluateExpression().compile(expression)
    assert searcher._narrowed_query("", predicate) == expected
    assert searcher._narrowed_query("a OR b", predicate) == f"(a OR b) {expected}"


def test_an_or_with_an_alias_word_is_left_to_having(searcher):
    searcher.alias_index = AliasIndex({"Japan": (["Sun"], None)})
    evaluator = EvaluateExpression()
    assert searcher._narrowed_query(
        "q", evaluator.compile("rating>=3 (tags=Sun OR width=7)")) == \
        "(q) rating>=3"
    # Without the alias word, Baloo finds more files: none is missing.
    assert searcher._narrowed_query(
        "q", evaluator.compile("tags=Sun rating=4 OR width=7")) == \
        "(q) ((rating=4) OR (width=7))"


def test_the_ranges_of_an_or_add_up(searcher, monkeypatch):
    # Worth looking for on its own, but not two of them.
    monkeypatch.setattr(search_module, "get_range_counts",
                        lambda name, accepts: (1000, 300, 500))
    evaluator = EvaluateExpression()
    for expression, expected in (
            ("width>5", "(q) width>5"), ("width>5 OR height>5", "q"),
            ("width>5 OR rating=1", "q"),
            ("width>5 rating=2 OR rating=1", "(q) ((rating=2) OR (rating=1))")):
        assert searcher._narrowed_query(
            "q", evaluator.compile(expression)) == expected


def test_narrowed_query_skips_tags_that_are_alias_words(searcher):
    # HAVING sees the aliases of the tags of a file as tags: Baloo does not.
    searcher.alias_index = AliasIndex(
        {"Travel/Xapón": (["Land of the Sun"], None)})
    for word in ("Sun", "sun", "land"):
        predicate = EvaluateExpression().compile(f"tags={word} rating>=3")
        assert searcher._narrowed_query("q", predicate) == "(q) rating>=3"
    predicate = EvaluateExpression().compile("tags=Kyoto")
    assert searcher._narrowed_query("q", predicate) == "(q) tags:Kyoto"


@pytest.mark.parametrize(("counts", "narrowed"), [
    # As in an index of 490,000 images: values, files and files with a width.
    ((2973, 497694, 497721), False),  # width>100
    ((2119, 310545, 497721), False),  # width>1000
    ((1619, 131707, 497721), True),  # width>1500
    ((184, 38082, 497721), True),  # width>4000
    ((0, 0, 497721), True),
    ((0, 0, 0), True),
    # The index cannot be read.
    (None, True),
])
def test_a_range_is_left_to_having_when_baloo_is_slower(
        searcher, monkeypatch, counts, narrowed):
    asked = []

    def get_range_counts(name, accepts):
        asked.append((name, [value for value in (99, 100, 101) if accepts(value)]))
        return counts

    monkeypatch.setattr(search_module, "get_range_counts", get_range_counts)
    predicate = EvaluateExpression().compile("width>100 rating>=3 height=100")
    assert searcher._narrowed_query("main", predicate) == (
        "(main) width>100 rating>=3 height=100" if narrowed
        else "(main) rating>=3 height=100")
    # Only a range has many values.
    assert asked == [("width", [101])]


@pytest.fixture
def two_files(searcher, monkeypatch):
    """The searcher of a Baloo that finds two files, with ratings 5 and 2,
    whatever it is asked, and the queries it gets."""
    queries = []

    def execute_query(self, options):
        queries.append(options["query"])
        return [{"id": "1", "path": "/a"}, {"id": "2", "path": "/b"}]

    monkeypatch.setattr(BagheeraSearcher, "_execute_query", execute_query)
    monkeypatch.setattr(
        BagheeraSearcher, "_get_item_info",
        lambda self, item, file_id, needs: {
            "rating": {1: 5, 2: 2}[file_id], "path": item["path"]})
    monkeypatch.setattr(search_module, "parse_date", lambda text: text)
    searcher.queries = queries
    return searcher


def paths_of(searcher, query, having, **options):
    searcher.reset_state()
    return [item["path"] for item in searcher.search(
        query, {}, {"having": having, **options})]


@pytest.mark.parametrize(("having", "expected"), [
    # Baloo may find more files: the expression is still evaluated.
    ("rating>=3 path:/", "(type:Image) rating>=3"),
    ("rating==05", "(type:Image) rating=5"),
])
def test_search_sends_the_narrowed_query_and_still_filters(
        two_files, having, expected):
    found = paths_of(two_files, "type:Image", having, limit=10, offset=0)
    assert found == (["/a"] if "path" in having else [])
    assert two_files.queries == [expected]


@pytest.mark.parametrize("sort", [None, "filename"])
def test_what_baloo_resolves_is_not_evaluated(two_files, sort):
    main = {"sort": sort} if sort else {}
    found = [item["path"] for item in two_files.search(
        "type:Image", main, {"having": "rating>=3"})]
    assert found == ["/a", "/b"]
    assert two_files.queries == ["(type:Image) rating>=3"]


def test_what_baloo_resolves_is_not_evaluated_in_the_subqueries(
        two_files, monkeypatch):
    monkeypatch.setattr(search_module, "top_folders", lambda: ["/"])
    monkeypatch.setattr(search_module, "stat_path",
                        lambda path: SimpleNamespace(st_mode=stat.S_IFREG))
    options = {"subqueries": [("AND", "beach", "rating=5 OR width>7")]}
    assert paths_of(two_files, "", None, **options) == ["/a", "/b"]
    assert two_files.queries[-1] == "(beach) ((rating=5) OR (width>7))"


@pytest.mark.parametrize(("expression", "exact"), [
    ("rating=5", True), ("rating:5", True), ("rating>05", True),
    ("width>=1920 height>=1080", True), ("width=7 OR (height=7 rating=1)", True),
    ("mimetype=jpeg", True), ("type=Image", True), ("type:audio", True),
    # "==" compares the texts, with their case.
    ("rating==5", True), ("rating==05", False), ("mimetype==jpeg", False),
    ("type==Image", False),
    # The words may be others, in another order or with something else.
    ("mimetype=image/jpeg", False), ("mimetype:jpeg", False),
    ("tags=AI", False), ("title=Rock", False), ("filename=a.jpg", False),
    ("modified>=2025-01-01", False),
    # Something that Baloo does not look for.
    ("rating!=5", False), ("NOT rating=5", False), ("rating=5 beach", False),
    ("rating=5 OR beach", False), ("rating=5 tags=AI", False),
    ("rating=5 OR tags=AI", False), ("rating=", False), ("width>height", False),
])
def test_conditions_that_baloo_resolves(expression, exact):
    assert _baloo_exact(EvaluateExpression().compile(expression)) is exact


def test_ranges_that_take_longer_than_the_evaluation_are_evaluated(
        two_files, monkeypatch):
    # The values of the range, the files with them and all the files.
    counts = {"width": (9000, 90, 100), "height": (2000, 100, 100)}
    monkeypatch.setattr(search_module, "get_range_counts",
                        lambda name, accepts: counts[name])
    assert paths_of(two_files, "", "height>7") == ["/a", "/b"]
    # Every term is sent, though alone it leaves out no file.
    assert two_files.queries == ["height>7"]
    assert paths_of(two_files, "", "width>7") == []
    assert paths_of(two_files, "", "height>7 OR width>7") == []
    assert paths_of(two_files, "", "height>7 height<9") == []
    assert two_files.queries[1:] == ["", "", ""]


@pytest.mark.parametrize("query", [
    # The terms would be part of the text of the quote.
    '"beach', 'tags:"Sci Fi', "(beach", "beach) OR (sea",
    # Baloo finds nothing for them, and leaves them out of another query.
    "()", "( )", "OR", "AND", "() OR ()",
])
def test_queries_that_cannot_be_joined_are_sent_alone(two_files, query):
    assert paths_of(two_files, query, "rating>=3") == ["/a"]
    assert two_files.queries == [query]


@pytest.mark.parametrize(("query", "expected"), [
    ("", "rating>=3"), ("  ", "rating>=3"), ("or", "(or) rating>=3"),
    ("ORB", "(ORB) rating>=3"), ("a OR", "(a OR) rating>=3"),
])
def test_queries_joined_to_the_terms(two_files, query, expected):
    assert paths_of(two_files, query, "rating>=3") == ["/a", "/b"]
    assert two_files.queries == [expected]
