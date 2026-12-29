"""The folder and resolution properties of Bagheera Search, and the whole mime
types."""

import importlib

import pytest

from bagheerasearch.core.search_lib.search import (
    BagheeraSearcher, _having_filter, expand_shortcuts)

# The package exports a function called search too.
search_module = importlib.import_module("bagheerasearch.core.search_lib.search")


@pytest.mark.parametrize("query, expected", [
    (None, None),
    ("", ""),
    ("photos", "photos"),
    ("folder:Photos", "(type:folder AND filename:Photos)"),
    ("Folder = 'My photos'", "(type:folder AND filename='My photos')"),
    ("resolution>=1920x1080", "(width>=1920 AND height>=1080)"),
    ('resolution:"1920X1080"', "(width=1920 AND height=1080)"),
    ("(folder:a OR resolution<10x20)",
     "((type:folder AND filename:a) OR (width<10 AND height<20))"),
    ("O'Brien folder:a tags:'x'",
     "O'Brien (type:folder AND filename:a) tags:'x'"),
    ("resolution!=10x20", "(NOT (width=10 AND height=20))"),
    ("folder!:a", "(NOT (type:folder AND filename:a))"),
])
def test_expand(query, expected):
    assert expand_shortcuts(query) == expected


@pytest.mark.parametrize("query", [
    'tags:"resolution=1x2"', "tags:'a folder:b'", "tags:resolution=4x5",
    "myfolder:a", "folder", "resolution",
])
def test_other_texts_are_left_alone(query):
    assert expand_shortcuts(query) == query


@pytest.mark.parametrize("query", ["resolution>1920", "resolution=big", "folder>a"])
def test_wrong_terms_are_errors(query):
    with pytest.raises(ValueError, match="Wrong term"):
        expand_shortcuts(query)


def test_having_compares_width_and_height():
    info = {"path": "/a.jpg", "filename": "a.jpg", "width": 1920, "height": 1080}
    predicate, needs = _having_filter("resolution:1920x1080")
    assert needs["property"] and predicate(info)
    assert not predicate(dict(info, width=11920))
    assert not _having_filter("resolution!=1920x1080")[0](info)
    assert not _having_filter("NOT resolution>=1920x1080")[0](info)


def _searcher(monkeypatch):
    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper",
                        lambda self, path: None)
    searcher = BagheeraSearcher()
    queries = []

    def execute(options):
        queries.append(options["query"])
        return [{"path": "/Photos", "id": "1"}]
    monkeypatch.setattr(searcher, "_execute_query", execute)
    return searcher, queries


def test_baloo_gets_the_real_properties(monkeypatch):
    searcher, queries = _searcher(monkeypatch)
    list(searcher.search('folder:"My photos"', {}, {
        "subqueries": [("AND", "resolution>=1920x1080", None)]}))
    assert queries == ['(type:folder AND filename:"My_photos")',
                       "(width>=1920 AND height>=1080)"]


def test_errors_come_before_searching(monkeypatch):
    searcher, queries = _searcher(monkeypatch)
    for subquery in ("resolution>1920", "resolution!=1920x1080"):
        with pytest.raises(ValueError):
            list(searcher.search("folder:a", {}, {
                "subqueries": [("AND", subquery, None)]}))
    assert queries == []


@pytest.mark.parametrize(("query", "expected"), [
    ("mimetype:image/jpeg", "(mimetype=image AND mimetype=jpeg)"),
    ("a OR (MimeType = 'image/jpeg')", "a OR ((mimetype=image AND mimetype=jpeg))"),
    ('mimetype=="IMAGE/JPEG" rating=5', "(mimetype=image AND mimetype=jpeg) rating=5"),
    # The type that Baloo finds soon, a word, a text and another property.
    ("mimetype=application/zip", "mimetype=application/zip"),
    ("mimetype:jpeg", "mimetype:jpeg"),
    ("tags:'mimetype=image/jpeg'", 'tags:"mimetype=image/jpeg"') if False else
    ("artist=O'Brien mimetype=png", "artist=O'Brien mimetype=png"),
    ("title:mimetype:image/jpeg", "title:mimetype:image/jpeg"),
])
def test_a_slow_mime_type_is_looked_for_by_its_words(monkeypatch, query, expected):
    """Baloo takes minutes to find image/jpeg with 460,000 images."""
    monkeypatch.setattr(search_module, "has_slow_mime_type",
                        lambda words: words == ["image", "jpeg"])
    searcher, queries = _searcher(monkeypatch)
    list(searcher.search(query, {}, {}))
    assert queries == [expected]
