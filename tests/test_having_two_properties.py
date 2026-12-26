"""HAVING conditions that compare two properties of a file."""
import importlib

import pytest

from bagheerasearch.core.search_lib import (
    unknown_properties, wrong_having_values)
from bagheerasearch.core.search_lib.search import BagheeraSearcher, _having_filter

# The package exports a function called search too.
search_module = importlib.import_module("bagheerasearch.core.search_lib.search")

FILES = {
    1: {"releaseyear": 1991, "tracknumber": 3, "artist": ["Queen"],
        "albumartist": "Queen", "title": "Innuendo", "genre": "Rock"},
    2: {"releaseyear": 2024, "tracknumber": 9, "artist": ["Queen", "David Bowie"],
        "albumartist": "Various", "title": "Rock"},
    3: {"title": "Sin año"},
}
DATES = {1: ("2020-01-01", "2020-01-01"), 2: ("2021-05-01", "2019-03-01"),
         3: ("2022-01-01", "2022-01-01")}
XATTRS = {1: {"rating": 8, "tags": ["Rock"]}, 2: {"rating": 4, "tags": ["Jazz"]}, 3: {}}
TYPES = {1: "Audio", 2: "Audio", 3: "Image"}


@pytest.fixture
def searcher(monkeypatch, having_is_evaluated):
    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda self, path: None)
    monkeypatch.setattr(BagheeraSearcher, "_execute_query", lambda self, options: [
        {"id": str(file_id), "path": f"/music/{file_id}"} for file_id in FILES])
    monkeypatch.setattr(
        search_module, "get_properties", lambda file_id, keys: {
            name: value for name, value in FILES[file_id].items()
            if name in dict(keys)})
    monkeypatch.setattr(
        search_module, "get_dates", lambda file_id, changed, modified: {
            name: day for name, day, read in zip(
                ("changed", "modified"), DATES[file_id], (changed, modified)) if read})
    monkeypatch.setattr(search_module, "get_xattr_terms",
                        lambda file_id, _comments: dict(XATTRS[file_id]))
    monkeypatch.setattr(search_module, "get_value_keys",
                        lambda file_ids, needs: list(file_ids))
    monkeypatch.setattr(search_module, "get_mime_type", lambda file_id: {
        "mimetype": "Unknown", "types": [TYPES[file_id]]})
    return BagheeraSearcher()


def found(searcher, having):
    searcher.reset_state()
    return [int(item["id"]) for item in searcher.search("", {}, {"having": having})]


@pytest.mark.parametrize(("having", "expected"), [
    # The property on the right is read, of whatever class it is.
    ("rating>tracknumber", [1]), ("tracknumber<rating", [1]),
    ("modified>releaseyear", [1]), ("releaseyear<modified", [1]),
    ("changed>modified", [2]), ("modified<changed", [2]),
    ("title:type", []), ("tags=title", []), ("tags=genre", [1]),
    ("NOT rating>tracknumber", [2, 3]),
    # A name in quotes is the property too.
    ('"tracknumber"=3', [1]), ("'rating'=4", [2]),
    # A quoted value is a text.
    ("title='genre'", []), ("rating<'tracknumber'", [1, 2]),
    # A list of values on the right.
    ("albumartist=artist", [1]), ("albumartist!=artist", [2, 3]),
    ("NOT albumartist=artist", [2, 3]), ("artist=albumartist", [1]),
    ("title:tags", []), ("genre=tags", [1]), ("genre!:tags", [2, 3]),
])
def test_both_properties_are_read(searcher, having, expected):
    assert found(searcher, having) == expected


@pytest.mark.parametrize("having", [
    "tracknumber<releaseyear", "releaseyear>tracknumber",
])
def test_a_file_without_the_property_is_not_compared_with_its_name(searcher, having):
    # "tracknumber" < "releaseyear" as texts is not a comparison of a file.
    assert found(searcher, having) == [1, 2]
    predicate, _needs = _having_filter("width<height")
    assert not predicate({"width": 1920})
    # A tag called as a property is found in the files without it.
    assert _having_filter("tags=title")[0]({"tags": ["Title"]})


@pytest.mark.parametrize(("having", "tags", "genre", "expected"), [
    # The tag called as the property, or the value of the property.
    ("tags=Genre", ["Genre"], "Rock", True), ("tags=Genre", ["Rock"], "Rock", True),
    ("tags=Genre", ["Jazz"], "Rock", False), ("tags:gen", ["Genre"], "Rock", True),
    ("tags==genre", ["Genre"], "Rock", False), ("tags==Genre", ["Genre"], "Rock", True),
    ("tags:Genre", ["My genre"], "Rock", True), ("tag=Genre", ["Genre"], "Rock", True),
    ("tags!=Genre", ["Genre"], "Rock", False), ("tags!=Genre", ["Rock"], "Rock", False),
    ("tags!=Genre", ["Jazz"], "Rock", True), ("tags!:Genre", ["My genre"], "x", False),
    ("NOT tags=Genre", ["Genre"], "Rock", False), ("tags!=Genre", [], "Rock", True),
    ("tags=Genre", ["Genre"], None, True), ("tags!=Genre", ["Genre"], None, False),
    # The other properties only compare the two.
    ("title=Genre", ["Genre"], "Rock", False),
])
def test_a_tag_called_as_a_property(having, tags, genre, expected):
    info = {"tags": tags, "title": "Genre"}
    if genre:
        info["genre"] = genre
    assert _having_filter(having)[0](info) is expected


@pytest.mark.parametrize(("having", "same"), [
    ("tag=Rock", "tags=Rock"), ("KIND=audio", "type=audio"),
    ("mtime>=2021-01-01", "modified>=2021-01-01"),
    ("changed>mtime", "changed>modified"), ("mtime>releaseyear", "modified>releaseyear"),
])
def test_the_other_names_of_baloo(searcher, having, same):
    assert found(searcher, having) == found(searcher, same) != []
    assert searcher._narrowed_query("", _having_filter(having)[0]) == \
        searcher._narrowed_query("", _having_filter(same)[0])
    # Only as names: a word and a quoted text are texts.
    assert not _having_filter("title=tag")[0]({"title": "x", "tags": ["x"]})
    assert not _having_filter("title='mtime'")[0]({"title": "x", "modified": "x"})


def test_only_the_classes_named_are_read():
    def read(having):
        needs = _having_filter(having)[1]
        return {need for need in ("property", "xattr", "mimetype", "dates", "entities")
                if needs[need]}
    assert read("rating>=5") == {"xattr"}
    assert read("rating>tracknumber") == {"xattr", "property"}
    assert read("title='rating'") == {"property"}
    assert read("tags=2024-01-01 OR holiday") == {"xattr"}
    assert read("title=type NOT modified>changed") == {"property", "mimetype", "dates"}
    assert read("artist=x") == {"property", "entities"}
    # The rating is always the one of the extended attributes.
    needs = _having_filter("rating>5 AND title:x")[1]
    assert [name for name, _key in needs["properties"]] == ["title"]


@pytest.mark.parametrize(("having", "expected"), [
    ("artits:a", ["artits"]), ("tracknumbr!=1 OR (Hieght>3 NOT tagz=x)",
                               ["hieght", "tagz", "tracknumbr"]),
    ("tag=x Kind=Image mtime>2024-01-01", []),
    ("content:x includeFolder=/f", ["content", "includefolder"]),
    ("ARTIST:a person:b musician:c width>height", []),
    ("holiday changed>2024-01-01 tags=Whatever 84=3", []),
    ("folder:Photos resolution>=10x10 MODIFIED TODAY", []),
    ('title="artits:a"', []), (None, []), ("", []),
])
def test_unknown_properties(having, expected):
    assert unknown_properties(having) == expected


@pytest.mark.parametrize(("condition", "expected"), [
    ("width>1920px", "number"), ("rating:high", "number"), ("duration!=300s", "number"),
    ("photofnumber>'2,8'", "number"), ("rating>person", "number"),
    ("type=Imagen", "type"), ("type!:imagen", "type"), ("kind!=Images", "type"),
    ("type==image", "type"),
    ("modified>10/06/2024", "date"), ("changed<yesterday", "date"),
    ("modified=2024-06", "date"), ("mtime>=2024-6-1", "date"),
    ("imagedatetime:june", "date"), ("creationdate>'june 2024'", "date"),
    ("imagedatetime=2024-06-10", "time"), ("creationdate!=2024", "time"),
])
def test_values_that_a_property_cannot_have(condition, expected):
    found = wrong_having_values(f"holiday OR NOT ({condition} tags=a)")
    assert [("".join(item[:3]), item[3]) for item in found] == [
        (condition.replace("'", ""), expected)]


@pytest.mark.parametrize("having", [
    "rating=05 width>=1920.0 rating>'8' framerate:29.9 photogpslongitude:'-'",
    # The other property, or whether it has a value.
    "width>height rating<tracknumber modified!=changed", "rating= OR type!=''",
    "type=image type:ima type==Image kind!=AUDIO type:'Íma'",
    "modified:2024-06 changed:06-10 modified>2024 modified=2024-06-10",
    "imagedatetime:2024-06-10 imagedatetime>=2024-06 "
    "creationdate='2024-06-10T10:20:30.000'",
    "title>high tags=Imagen artist='2,8' holiday", "foo=bar",
    "resolution>=1920x1080 MODIFIED LAST 3 DAYS", "", None,
])
def test_values_that_a_property_can_have(having):
    assert wrong_having_values(having) == []


def test_a_wrong_value_is_said_once():
    assert len(wrong_having_values("width>9px OR (width>9px NOT width>9px)")) == 1
