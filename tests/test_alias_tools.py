"""The alias format and lookups shared by Bagheera Image Viewer and Search."""
import lmdb
import pytest

from bagheeraview.core.tag_information import TagInformationStore
from bagheerasearch.tools.alias_tools import (
    AliasError, AliasIndex, clean_alias, clean_aliases, decode_aliases,
    encode_aliases, load_alias_index, normalize_name, resolve_real_name)


@pytest.mark.parametrize("first, second", [
    ("Kōno", "Kono"),
    ("山田ハナコ", "山田はなこ"),
    ("ＨＡＮＡ", "hana"),
    ("  Ana   García ", "ana garcia"),
    ("ｶﾞｸ", "がく"),
    ("Straße", "STRASSE"),
])
def test_normalize_name_ignores_irrelevant_differences(first, second):
    assert normalize_name(first) == normalize_name(second)


def test_normalize_name_keeps_the_japanese_voiced_marks():
    assert normalize_name("が") != normalize_name("か")
    assert normalize_name("パ") != normalize_name("ハ")


def test_clean_alias():
    assert clean_alias("  Ana   García ") == "Ana García"
    with pytest.raises(AliasError) as empty:
        clean_alias("   ")
    assert empty.value.reason == "empty"
    # The separators of tag levels, of tags and of the aliases of a card.
    for alias in ("Ana/Anita", "Ana, Anita", "Ana; Anita"):
        with pytest.raises(AliasError) as separator:
            clean_alias(alias)
        assert separator.value.reason == "separator"


def test_clean_aliases_drops_empty_repeated_and_own_names():
    aliases = clean_aliases("Person/Yamada Hanako", [
        "山田はなこ", " ", "YAMADA HANAKO", "山田ハナコ", "Hanako  Yamada", "山田はなこ"])

    assert aliases == ["山田はなこ", "Hanako Yamada"]
    with pytest.raises(AliasError):
        clean_aliases("Person/Ana", ["Anita", "Ana/B"])


def test_resolve_real_name():
    aliases = ["Anita", "Ana López"]

    assert resolve_real_name("Person/Ana García", aliases, "ana lopez") == "Ana López"
    assert resolve_real_name("Person/Ana García", aliases, "ANA GARCIA") == "Ana García"
    assert resolve_real_name("Person/Ana García", aliases, "Juana") is None
    assert resolve_real_name("Person/Ana García", aliases, None) is None


def test_encode_and_decode():
    record = encode_aliases(["Anita", "山田はなこ"], "Anita")

    assert decode_aliases(record) == (["Anita", "山田はなこ"], "Anita")
    assert decode_aliases(encode_aliases(["Anita"])) == (["Anita"], None)
    assert decode_aliases(None) == ([], None)
    assert decode_aliases(b"not json") == ([], None)


def test_alias_index_lookups():
    index = AliasIndex({
        "Person/Carmen Ruiz": (["Abuela", "Mamá"], "Mamá"),
        "Person/Rosa Vidal": (["Abuela"], None),
        "Person/Empty": ([], None),
    })

    assert len(index) == 2 and "Person/Empty" not in index.tags()
    assert index.tags_for("ABUELA") == ["Person/Carmen Ruiz", "Person/Rosa Vidal"]
    assert index.tags_for("mama") == ["Person/Carmen Ruiz"]
    assert index.tags_for("Carmen") == []
    assert index.aliases("Person/Carmen Ruiz") == ["Abuela", "Mamá"]
    assert index.real_name("Person/Carmen Ruiz") == "Mamá"
    assert index.real_name("Person/Rosa Vidal") is None
    assert index.matching_aliases("Person/Carmen Ruiz", "abu") == ["Abuela"]
    assert index.matching_aliases("Person/Carmen Ruiz", "") == []
    assert not AliasIndex()


def test_load_alias_index_reads_the_store(tmp_path):
    path = str(tmp_path / "tag_information")
    store = TagInformationStore(path)
    store.set_aliases("Person/Ana García", ["Anita"], real_name="Anita")
    # LMDB does not allow two environments on one path in a process.
    store.env.close()

    index = load_alias_index(path)

    assert index.aliases("Person/Ana García") == ["Anita"]
    assert index.real_name("Person/Ana García") == "Anita"


def test_load_alias_index_without_aliases(tmp_path):
    assert not load_alias_index(str(tmp_path / "missing"))

    # A store written before aliases existed has no aliases database.
    path = tmp_path / "old"
    env = lmdb.open(str(path), max_dbs=3)
    env.open_db(b"tags")
    env.close()
    assert not load_alias_index(str(path))
