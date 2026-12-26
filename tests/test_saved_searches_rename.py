"""What names a renamed tag in the text of a search."""
import pytest

from bagheerasearch.core import savedsearches
from bagheerasearch.core.savedsearches import SearchRenamer

TAGS = [
    "Person/Yamada Hanako", "Person/Yamada Hanako/Child", "Person/Tanaka Ringo",
    "Person/Ana", "Person/Ana García", "Friends/Tanaka Ringo", "Trips/Beach",
    "Trips/Beach/Night", "Person/Ringo"]
HANAKO = "Person/Yamada Hanako"


@pytest.fixture
def rename(monkeypatch):
    """Rename a tag in a search, with the tags of the index."""
    def rename_tag(search, old_tag, new_tag, tags=TAGS):
        monkeypatch.setattr(savedsearches, "_indexed_tags", lambda: tags)
        return SearchRenamer(old_tag, new_tag).rename(search)
    return rename_tag


@pytest.mark.parametrize("search, expected", (
    # The whole path, and the tags below it.
    ('tags="Person/Yamada Hanako"', 'tags="Person/Hana"'),
    ("tags='person/yamada hanako'", "tags='Person/Hana'"),
    ('search:/tag:"Person/Yamada_Hanako/Child" rating>=8',
     'search:/tag:"Person/Hana/Child" rating>=8'),
    ('beach (TAGS = "Person/Yamada Hanako" OR tags=Trips)',
     'beach (TAGS = "Person/Hana" OR tags=Trips)'),
    ("tags=Person/Yamada_Hanako", "tags=Person/Hana"),
    # HAVING, with its own operators.
    ('tags=Trips HAVING tags=="Person/Yamada Hanako" AND tags!="Person/Yamada Hanako"',
     'tags=Trips HAVING tags=="Person/Hana" AND tags!="Person/Hana"'),
    ('beach HAVING NOT tags!:"Person/Yamada Hanako"',
     'beach HAVING NOT tags!:"Person/Hana"'),
    # One term per word or per level, as the viewer wrote them.
    ("tags='Person' tags='Yamada' tags='Hanako'", 'tags="Person/Hana"'),
    ('tags="Person" tags="Yamada Hanako" tags="Child" beach',
     'tags="Person/Hana/Child" beach'),
    ("tags=Trips tags=Beach tags=Person tags=Yamada tags=Hanako tags=Trips",
     'tags=Trips tags=Beach tags="Person/Hana" tags=Trips'),
    # Only its last level.
    ('tags="Yamada Hanako"', 'tags="Hana"'),
    ("tags=Yamada_Hanako/Child", "tags=Hana/Child"),
    ("tags=Yamada tags=Hanako", "tags=Yamada tags=Hanako"),
))
def test_the_tag_is_renamed(rename, search, expected):
    assert rename(search, HANAKO, "Person/Hana") == expected


@pytest.mark.parametrize("search", (
    "Yamada Hanako",
    '"tags=Person/Yamada_Hanako"',
    'title="tags=Person/Yamada_Hanako"',
    r"\tags=Person/Yamada_Hanako",
    'person="Yamada Hanako"',
    "hashtags=Person/Yamada_Hanako",
    'tags="Person/Yamada"',
    'tags="Person/Yamada Hanako 2"',
    'tags="Family/Person/Yamada Hanako"',
    "tags=Hanako",
    # Not all of them are for the same tag.
    "tags=Person OR tags=Yamada OR tags=Hanako",
    "tags=Person beach tags=Yamada tags=Hanako",
    "NOT tags=Person tags=Yamada tags=Hanako",
    "tags=Person tags!=Yamada tags=Hanako",
    # Not searches.
    "file:/photos/tags=Person/Yamada_Hanako",
    "/photos/tags=Person/Yamada_Hanako",
    "~/tags=Person/Yamada_Hanako",
    "layout:/tags=Person/Yamada_Hanako",
    "", None, 5,
))
def test_other_searches_are_left_alone(rename, search):
    assert rename(search, HANAKO, "Person/Hana") == search


def test_longer_names_are_other_tags(rename):
    for search in ('tags="Person/Ana García"', "tags=Person tags=Ana tags=García",
                   'tags="Ana García"', "tags=Ana"):
        assert rename(search, "Person/Ana", "Person/Anne") == search
    assert rename("tags=Person tags=Ana tags=Beach", "Person/Ana", "Person/Anne") \
        == 'tags="Person/Anne" tags=Beach'


def test_a_last_level_that_other_tags_have_is_left_alone(rename):
    old = "Person/Tanaka Ringo"
    assert rename('tags="Tanaka Ringo"', old, "Person/Rin") == 'tags="Tanaka Ringo"'
    assert rename('tags="Person/Tanaka Ringo"', old, "Person/Rin") \
        == 'tags="Person/Rin"'
    # And one that would then find other tags is written whole.
    assert rename('tags="Yamada Hanako"', HANAKO, "Person/Tanaka") \
        == 'tags="Person/Tanaka"'


def test_a_last_level_that_the_new_name_has_is_left_alone(rename):
    for new_tag in ("Family/Yamada Hanako", "Person/Yamada Hanako/2020",
                    "Yamada Hanako"):
        assert rename('tags="Yamada Hanako"', HANAKO, new_tag) \
            == 'tags="Yamada Hanako"'
    assert rename('tags="Yamada Hanako/Child"', HANAKO, "Family/Yamada Hanako") \
        == 'tags="Yamada Hanako/Child"'
    assert rename('tags="Yamada Hanako/Child"', HANAKO, f"{HANAKO}/2020") \
        == 'tags="2020/Child"'


def test_a_parent_tag(rename):
    assert rename('tags=Trips tags="Trips/Beach"', "Trips", "Days out") \
        == 'tags="Days out" tags="Days out/Beach"'
    assert rename("tags=Trips tags=Beach tags=Night", "Trips", "Days") \
        == 'tags="Days/Beach/Night"'
    assert rename("tags=Beach tags=Beach/Night", "Trips/Beach", "Trips/Sea") \
        == "tags=Sea tags=Sea/Night"


@pytest.mark.parametrize("tags", (
    ["Person/Hana", "Person/Hana/Child"],  # The files are renamed already.
    [HANAKO, "Person/Hana/Child"], []))
def test_the_files_may_have_either_name(rename, tags):
    for search, expected in (
            ("tags=Person tags=Yamada tags=Hanako", 'tags="Person/Hana"'),
            ('tags="Yamada Hanako"', 'tags="Hana"')):
        assert rename(search, HANAKO, "Person/Hana", tags) == expected
        assert rename(expected, HANAKO, "Person/Hana", tags) == expected


def test_without_the_index_only_the_whole_name_is_renamed(rename):
    for search, expected in (
            ('tags="Person/Yamada Hanako"', 'tags="Person/Hana"'),
            ("tags=Person tags=Yamada tags=Hanako", 'tags="Person/Hana"'),
            ("tags=Person tags=Yamada tags=Hanako tags=Trips",
             "tags=Person tags=Yamada tags=Hanako tags=Trips"),
            ('tags="Yamada Hanako"', 'tags="Yamada Hanako"')):
        assert rename(search, HANAKO, "Person/Hana", None) == expected


def test_the_accents_may_be_left_out(rename):
    for search, expected in (("tags=person/garcia", "tags=Person/Ana"),
                             ("tags=Person tags=Garcia", 'tags="Person/Ana"'),
                             ("tags=GARCÍA", "tags=Ana")):
        assert rename(search, "Person/García", "Person/Ana", []) == expected


def test_tags_that_only_differ_in_the_accents(rename):
    tags = ["Person/José", "Person/Jose"]
    assert rename("tags=Person/Jose", "Person/José", "Person/Pepe", tags) \
        == "tags=Person/Jose"
    assert rename("tags=Person/JOSÉ", "Person/José", "Person/Pepe", tags) \
        == "tags=Person/Pepe"
    assert rename("tags=Person/Jose", "Person/José", "Person/Pepe", tags[:1]) \
        == "tags=Person/Pepe"


@pytest.mark.parametrize("new_tag, expected", (
    ("Trips/Sea", "tags=Trips/Sea"),
    ("Trips/The sea", 'tags="Trips/The sea"'),
    ("Trips/Sea (2020)", 'tags="Trips/Sea (2020)"'),
    ('Trips/The "sea"', "tags='Trips/The \"sea\"'"),
    ("Trips/O'Sea", 'tags="Trips/O\'Sea"'),
    ("AND", 'tags="AND"'),
    ("""O'Sea "a\"""", "tags=Trips/Beach"),  # It cannot be written.
))
def test_quotes(rename, new_tag, expected):
    assert rename("tags=Trips/Beach", "Trips/Beach", new_tag) == expected


def test_names_without_letters(rename):
    assert rename("tags=Trips/★ tags=★", "Trips/★", "Trips/Best", ["Trips/★"]) \
        == "tags=Trips/Best tags=Best"
    assert rename("tags=Trips/☆", "Trips/★", "Trips/Best", ["Trips/★"]) \
        == "tags=Trips/☆"


def test_equal_searches_are_left_once(rename):
    rename("", "a", "b")  # Sets the tags of the index.
    assert SearchRenamer(HANAKO, "Person/Ana").rename_all(
        ["beach", f'tags="{HANAKO}"', 'tags="Person/Ana"', "file:/a"]) \
        == ["beach", 'tags="Person/Ana"', "file:/a"]


def test_the_index_is_only_read_if_a_search_may_have_the_tag(monkeypatch):
    reads = []
    monkeypatch.setattr(
        savedsearches, "_indexed_tags", lambda: reads.append(1) or TAGS)
    searches = SearchRenamer(HANAKO, "Person/Hana")
    searches.rename_all(["beach", "tags=Trips/Beach", "tags=Hanako"])
    assert not reads
    searches.rename_all(['tags="Yamada Hanako"'] * 3 + ["tags=Yamada tags=Hanako"])
    assert len(reads) == 1


def test_an_index_that_cannot_be_read(monkeypatch):
    def fail():
        raise OSError("No index")
    monkeypatch.undo()  # The function itself, not the one of conftest.py.
    monkeypatch.setattr("bagheerasearch.tools.baloo_tools.list_tags", fail)
    assert savedsearches._indexed_tags() is None
