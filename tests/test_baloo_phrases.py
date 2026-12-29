"""Quoted texts reach Baloo as phrases, whatever the quotes.

Baloo finds tags:"Science Fiction" and tags:Science_Fiction alike, in every
property, but takes tags:'Science Fiction' as two words anywhere. Checked on
a real index: generator:'Adobe Photoshop' found nothing where
generator:"Adobe Photoshop" found 14711 files.
"""

import importlib

import pytest

from bagheeraview.core.imagescanner import baloo_search_arguments

search_module = importlib.import_module("bagheerasearch.core.search_lib.search")
baloo_phrases = search_module.baloo_phrases


@pytest.mark.parametrize("query, expected", [
    ('tags:"Science Fiction"', 'tags:"Science_Fiction"'),
    ("tags:'Science Fiction'", 'tags:"Science_Fiction"'),
    ("usercomment:'perfect  face'", 'usercomment:"perfect_face"'),
    ('tags="Science Fiction"', 'tags="Science_Fiction"'),
    ('tags=="Science Fiction"', 'tags=="Science_Fiction"'),
    ('"perfect face" type:Image', '"perfect_face" type:Image'),
    ("(tags:'a b' OR tags:c)", '(tags:"a_b" OR tags:c)'),
    ('tags:"Work" OR tags:"Science Fiction"', 'tags:"Work" OR tags:"Science_Fiction"'),
    ('usercomment:"(office suit)"', 'usercomment:"(office_suit)"'),
    ('tags:"Sea Birds*"', 'tags:"Sea_Birds*"'),
    # Baloo has no escapes: a double quote inside single quotes separates.
    ("title:'say \"hi\" now'", 'title:"say_hi_now"'),
    # Baloo finds nothing for type:'Image' nor width>'1920'.
    ("tags:'Work' type:'Image'", 'tags:"Work" type:"Image"'),
    ("width>'1920' modified>='2024-06-10'", 'width>"1920" modified>="2024-06-10"'),
    ("tags:''", 'tags:""'),
    # Left as written: no spaces, no quotes, an apostrophe in a word, a
    # quote that is not closed.
    ('tags:"Work"', 'tags:"Work"'),
    ("rating>=4 type:Image", "rating>=4 type:Image"),
    ("artist=O'Brien type:Image", "artist=O'Brien type:Image"),
    ("artist=O'Brien title:'a b'", "artist=O'Brien title:\"a_b\""),
    ('tags:"Science Fiction', 'tags:"Science Fiction'),
    ("", ""),
    (None, None),
])
def test_quoted_texts_are_phrases(query, expected):
    assert baloo_phrases(query) == expected


def test_a_quoted_not_is_still_a_word():
    query = 'tags:"NOT this"'
    search_module.check_baloo_query(query)
    assert baloo_phrases(query) == 'tags:"NOT_this"'


class _Aliases:
    def tags_for(self, value):
        return ["Travel/Costa da Morte"] if value == "Fisterra" else []


@pytest.fixture
def searcher(monkeypatch):
    monkeypatch.setattr(search_module.BagheeraSearcher, "_load_baloo_wrapper",
                        lambda self, path: None)
    queries = []

    def execute(self, options):
        queries.append(options.get("query"))
        if options.get("type") == "folder":
            return [{"id": "1", "path": "/photos"}]
        return [{"id": "2", "path": "/photos/a.jpg"}]

    monkeypatch.setattr(search_module.BagheeraSearcher, "_execute_query", execute)
    searcher = search_module.BagheeraSearcher(alias_index=_Aliases())
    searcher.queries = queries
    return searcher


def _search(searcher, query, other=None):
    from bagheerasearch.core.app import parse_query_clauses
    query_text, having, subqueries = parse_query_clauses(query)
    options = {"having": having, "limit": 99, "offset": 0}
    if subqueries:
        options["subqueries"] = subqueries
    options.update(other or {})
    return list(searcher.search(query_text, {}, options))


def test_the_main_query_is_sent_with_its_phrases(searcher):
    _search(searcher, "type:Image tags:'Science Fiction'")
    assert searcher.queries == ['type:Image tags:"Science_Fiction"']


def test_subqueries_are_sent_with_their_phrases(searcher):
    _search(searcher, "tags:'a b' SUBQUERY usercomment:'perfect face' "
                      "AND NOT SUBQUERY tags:\"c d\"")
    assert searcher.queries == [
        'tags:"a_b"', 'usercomment:"perfect_face"', 'tags:"c_d"']


def test_the_tags_of_an_alias_are_phrases_too(searcher):
    _search(searcher, "tags:Fisterra")
    assert searcher.queries == [
        '(tags:Fisterra OR tags="Travel/Costa_da_Morte")']


def test_having_keeps_its_spaces(searcher, monkeypatch):
    # HAVING is not sent to Baloo as written: it compares the values.
    monkeypatch.setattr(search_module.BagheeraSearcher, "_get_item_info",
                        lambda self, item, file_id, needs: {"tags": ["science fiction"]})
    found = _search(searcher, 'type:Image HAVING tags="Science Fiction"')
    assert [item["path"] for item in found] == ["/photos/a.jpg"]
    assert searcher.queries == ["type:Image"]


@pytest.mark.parametrize("query, expected", [
    ('tags:"Sea Birds" type:Image', ['tags:"Sea_Birds"', "type:Image"]),
    ("tags:'Sea Birds'", ['tags:"Sea_Birds"']),
    ('"perfect face"', ['"perfect_face"']),
    ('tags:"Sea Birds" OR tags:"Red flash"',
     ['tags:"Sea_Birds"', "OR", 'tags:"Red_flash"']),
    ('usercomment:"(office suit)"', ['usercomment:"(office_suit)"']),
    ("title:'say \"hi\" now'", ['title:"say_hi_now"']),
    ('tags:"Work"', ['tags:"Work"']),
    ("type:'Image' width>'1920'", ['type:"Image"', 'width>"1920"']),
    ("tags:''", ["tags:''"]),
    ("artist=O'Brien'", ["artist=O'Brien'"]),
    # The values of the options are left as written.
    ('-d "/a b/c" tags:"x y"', ["-d", "/a b/c", 'tags:"x_y"']),
    ('-t image "a b"', ["-t", "image", '"a_b"']),
])
def test_the_baloo_command_gets_the_phrases(query, expected):
    assert baloo_search_arguments(query) == expected


def test_the_view_calls_baloosearch_with_the_phrases(monkeypatch):
    from types import SimpleNamespace
    from bagheeraview.core import imagescanner
    from bagheeraview.core.imagescanner import ImageScanner
    monkeypatch.setitem(imagescanner.APP_CONFIG, "search_engine", "Baloo")
    monkeypatch.setattr(imagescanner, "SEARCH_CMD", ["baloosearch6", "--type", "image"])
    commands = []

    def check_output(cmd, text):
        commands.append(cmd)
        return "/photos/a.jpg\n"

    monkeypatch.setattr(imagescanner.subprocess, "check_output", check_output)
    scanner = SimpleNamespace(_is_running=True, _seen_files=set(), all_files=[],
                              _update_viewers=lambda: None)
    ImageScanner._search(scanner, "tags:'Science Fiction' type:Image")
    assert commands == [["baloosearch6", "--type", "image",
                         'tags:"Science_Fiction"', "type:Image"]]
    assert scanner.all_files == ["/photos/a.jpg"]
