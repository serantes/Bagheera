"""Bagheera Search finds a person by any of their names."""
import importlib
import sys
from types import ModuleType

import pytest

import bagheerasearch.tools.alias_tools as alias_package
from bagheerasearch.core.app import main
from bagheerasearch.core.search_lib.search import (
    BagheeraSearcher, _get_evaluator, with_alias_tags)
from bagheerasearch.tools.alias_tools import AliasIndex, expand_tag_aliases
from bagheerasearch.tools.baloo_tools import BalooTools

ALIASES = AliasIndex({
    "Gals/Asian/Iori Io": (["伊織いお"], "伊織いお"),
    "Person/Ana García": (["Anita", "Ana López"], None),
    "Person/Carmen Ruiz": (["Abuela"], None),
    "Person/Rosa Vidal": (["Abuela"], None),
})


@pytest.mark.parametrize("query, expected", [
    ("tags:Anita", '(tags:Anita OR tags="Person/Ana García")'),
    ("tags=anita", '(tags=anita OR tags="Person/Ana García")'),
    ('tags:"Ana López"', '(tags:"Ana López" OR tags="Person/Ana García")'),
    ('Tags:"伊織イオ"', '(Tags:"伊織イオ" OR tags="Gals/Asian/Iori Io")'),
    ("tag:Abuela",
     '(tag:Abuela OR tags="Person/Carmen Ruiz" OR tags="Person/Rosa Vidal")'),
    ("(tags:Anita OR type:Image) beach",
     '((tags:Anita OR tags="Person/Ana García") OR type:Image) beach'),
    ("tags:Ana", "tags:Ana"),
    ("Anita", "Anita"),
    ('filename:"tags:Anita"', 'filename:"tags:Anita"'),
    ("mytags:Anita", "mytags:Anita"),
])
def test_expand_tag_aliases(query, expected):
    assert expand_tag_aliases(query, ALIASES) == expected


def test_expand_tag_aliases_without_aliases():
    assert expand_tag_aliases("tags:Anita", None) == "tags:Anita"
    assert expand_tag_aliases("tags:Anita", AliasIndex()) == "tags:Anita"
    assert expand_tag_aliases(None, ALIASES) is None


def test_tags_with_a_double_quote_are_not_added():
    aliases = AliasIndex({'Person/The "Boss"': (["Boss"], None)})

    assert expand_tag_aliases("tags:Boss", aliases) == "tags:Boss"


def test_with_alias_tags_adds_the_alias_terms():
    tags = BalooTools._expand_tags(["Person/Ana García", "Places/Beach"])

    expanded = with_alias_tags(tags, ALIASES)

    assert set(tags) < set(expanded)
    for term in ("Anita", "Ana López", "López", "Lopez"):
        assert term in expanded
    assert with_alias_tags(tags, None) == tags
    assert with_alias_tags(["Places/Beach"], ALIASES) == ["Places/Beach"]


@pytest.fixture
def searcher(monkeypatch):
    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper",
                        lambda self, path: None)
    return BagheeraSearcher(alias_index=ALIASES)


def test_parse_properties_expands_the_aliases(searcher):
    assert searcher.parse_properties("tags:Anita") == \
        '(tags:Anita OR tags="Person/Ana García")'


@pytest.mark.parametrize("having, matches", [
    ("tags=Anita", True),
    ("tags:anit", True),
    ("tags=López", True),
    ("NOT tags=Anita", False),
    ("tags=Abuela", False),
])
def test_having_sees_the_aliases_of_the_tags(searcher, monkeypatch, having, matches):
    # The package has a "search" function that hides the module.
    search_module = importlib.import_module("bagheerasearch.core.search_lib.search")
    monkeypatch.setattr(search_module, "get_xattr_terms", lambda _file_id: {
        "tags": BalooTools._expand_tags(["Person/Ana García"])})
    needs = {"xattr": True, "property": False, "mimetype": False, "dates": False}

    info = searcher._get_item_info({"path": "/photos/a.jpg"}, 1, needs)

    assert _get_evaluator().compile(having)(info) is matches


def test_cli_reads_the_aliases_unless_disabled(tmp_path, monkeypatch, capsys):
    created = []

    class FakeSearcher:
        def __init__(self, alias_index=None):
            created.append(alias_index)

        def search(self, *_args):
            return iter(())

    fake_module = ModuleType("bagheerasearch.core.search_lib")
    fake_module.BagheeraSearcher = FakeSearcher
    monkeypatch.setitem(sys.modules, "bagheerasearch.core.search_lib", fake_module)
    monkeypatch.setattr(alias_package, "load_alias_index", lambda: ALIASES)

    monkeypatch.setattr(sys, "argv", ["bagheerasearch", "tags:Anita", "-v"])
    main()
    assert created == [ALIASES]
    out = capsys.readouterr().out
    assert "Query with aliases: '(tags:Anita OR tags=\"Person/Ana García\")'" in out

    monkeypatch.setattr(sys, "argv", ["bagheerasearch", "tags:Anita", "-v", "--no-aliases"])
    main()
    assert created == [ALIASES, None]
    assert "Query with aliases" not in capsys.readouterr().out
