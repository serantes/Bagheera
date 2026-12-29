"""Bagheera Search finds a tag by any of its names."""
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
    "Person/Yamada Hanako": (["山田はなこ"], "山田はなこ"),
    "Person/Ana García": (["Anita", "Ana López"], None),
    "Person/Carmen Ruiz": (["Abuela"], None),
    "Person/Rosa Vidal": (["Abuela"], None),
    # Aliases are not only for people.
    "Places/Japan/Kyoto/Kinkaku-ji": (["Rokuon-ji", "金閣寺"], "Rokuon-ji"),
    "Person/Sean Kelly": (["O'Kelly"], None),
    "Travel": (["Viaxes"], None),
    "Travel/Xapón": (["Nihon", "日本"], None),
})


@pytest.mark.parametrize("query, expected", [
    ("tags:Anita", '(tags:Anita OR tags="Person/Ana García")'),
    ("tags=anita", '(tags=anita OR tags="Person/Ana García")'),
    ('tags:"Ana López"', '(tags:"Ana López" OR tags="Person/Ana García")'),
    ('Tags:"山田ハナコ"', '(Tags:"山田ハナコ" OR tags="Person/Yamada Hanako")'),
    ("tag:Abuela",
     '(tag:Abuela OR tags="Person/Carmen Ruiz" OR tags="Person/Rosa Vidal")'),
    ("(tags:Anita OR type:Image) beach",
     '((tags:Anita OR tags="Person/Ana García") OR type:Image) beach'),
    ("tags:rokuon-ji",
     '(tags:rokuon-ji OR tags="Places/Japan/Kyoto/Kinkaku-ji")'),
    ('tags:"金閣寺"', '(tags:"金閣寺" OR tags="Places/Japan/Kyoto/Kinkaku-ji")'),
    ("tags:Ana", "tags:Ana"),
    ("Anita", "Anita"),
    ('filename:"tags:Anita"', 'filename:"tags:Anita"'),
    ("mytags:Anita", "mytags:Anita"),
    # An apostrophe only opens a quoted text where a value starts.
    ("tags:O'Kelly", """(tags:O'Kelly OR tags="Person/Sean Kelly")"""),
    ("don't tags:Anita can't", """don't (tags:Anita OR tags="Person/Ana García") can't"""),
    ("title:'tags:Anita'", "title:'tags:Anita'"),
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


def test_inherited_aliases_include_the_levels_above():
    assert ALIASES.inherited_aliases("Travel/Xapón/Kyoto") == ["Viaxes", "Nihon", "日本"]
    assert ALIASES.inherited_aliases("Travel/Xapón") == ["Viaxes", "Nihon", "日本"]
    assert ALIASES.inherited_aliases("Travel") == ["Viaxes"]
    # Only whole levels: "Travel/Xa" is not a level of "Travel/Xapón".
    assert ALIASES.inherited_aliases("Travel/Xa") == ["Viaxes"]
    assert ALIASES.inherited_aliases("Places/Beach") == []
    assert AliasIndex().inherited_aliases("Travel/Xapón") == []


def test_with_alias_tags_adds_the_aliases_of_the_levels_above():
    expanded = with_alias_tags(BalooTools._expand_tags(["Travel/Xapón/Kyoto"]), ALIASES)

    for term in ("Nihon", "日本", "Viaxes"):
        assert term in expanded
    # An alias replaces a whole name, not a level of a path.
    assert "Travel/Nihon/Kyoto" not in expanded


@pytest.fixture
def searcher(monkeypatch):
    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper",
                        lambda self, path: None)
    return BagheeraSearcher(alias_index=ALIASES)


def test_parse_properties_expands_the_aliases(searcher):
    assert searcher.parse_properties("tags:Anita") == \
        '(tags:Anita OR tags="Person/Ana_García")'


@pytest.mark.parametrize("having, matches", [
    ("tags=Anita", True),
    ("tags:anit", True),
    ("tags=López", True),
    ("NOT tags=Anita", False),
    ("tags=Abuela", False),
    ("tags=Nihon", True),
    ("tags=Nihon AND tags=Kyoto", True),
])
def test_having_sees_the_aliases_of_the_tags(searcher, monkeypatch, having, matches):
    # The package has a "search" function that hides the module.
    search_module = importlib.import_module("bagheerasearch.core.search_lib.search")
    monkeypatch.setattr(search_module, "get_xattr_terms", lambda _file_id, _comments=True: {
        "tags": BalooTools._expand_tags(["Person/Ana García", "Travel/Xapón/Kyoto"])})
    needs = {"xattr": True, "property": False, "mimetype": False, "dates": False}

    info = searcher._get_item_info({"path": "/photos/a.jpg"}, 1, needs)

    assert _get_evaluator().compile(having)(info) is matches


def test_cli_reads_the_aliases_unless_disabled(tmp_path, monkeypatch, capsys):
    created = []

    class FakeSearcher:
        def __init__(self, alias_index=None, **_kwargs):
            created.append(alias_index)

        def search(self, *_args):
            return iter(())

        def search_paths(self, *_args):
            return None

    fake_module = ModuleType("bagheerasearch.core.search_lib")
    fake_module.BagheeraSearcher = FakeSearcher
    fake_module.unknown_query_properties = lambda query: []
    fake_module.wrong_query_values = lambda query: []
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


def test_cli_searches_with_only_a_year(monkeypatch, capsys):
    searches = []

    class FakeSearcher:
        def __init__(self, **_kwargs):
            pass

        def search(self, query, main_options, _other_options):
            searches.append((query, main_options))
            return iter(())

        def search_paths(self, *_args):
            return None

    fake_module = ModuleType("bagheerasearch.core.search_lib")
    fake_module.BagheeraSearcher = FakeSearcher
    monkeypatch.setitem(sys.modules, "bagheerasearch.core.search_lib", fake_module)
    monkeypatch.setattr(sys, "argv", ["bagheerasearch", "--no-aliases", "--year", "2025"])
    main()
    assert searches == [("", {"year": 2025})]

    monkeypatch.setattr(sys, "argv", ["bagheerasearch", "--limit", "5"])
    main()
    assert len(searches) == 1
    assert "usage:" in capsys.readouterr().out
