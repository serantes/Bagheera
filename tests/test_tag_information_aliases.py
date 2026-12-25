"""The tag information store keeps the aliases and real name of each tag."""
import pytest

from bagheeraview.core.tag_information import (
    TagInformationConflict, TagInformationStore)
from bagheerasearch.tools.alias_tools import AliasError


@pytest.fixture
def store(tmp_path):
    database = TagInformationStore(str(tmp_path / "tag_information"))
    try:
        yield database
    finally:
        database.env.close()


TAG = "Person/Tanaka Ringo"


def test_aliases_and_real_name(store):
    assert store.get_aliases(TAG) == []
    assert store.get_real_name(TAG) is None

    stored = store.set_aliases(TAG, ["田中りんご", " 佐藤こむぎ ", "TANAKA RINGO"],
                               real_name="佐藤こむぎ")

    assert stored == ["田中りんご", "佐藤こむぎ"]
    assert store.get_aliases(TAG) == stored
    assert store.get_real_name(TAG) == "佐藤こむぎ"
    assert store.all_aliases() == {TAG: (stored, "佐藤こむぎ")}
    # Katakana and hiragana are the same name.
    assert store.alias_index().tags_for("田中リンゴ") == [TAG]
    assert store.alias_index().tags_for("田中りんね") == []


def test_real_name_is_kept_until_its_alias_is_deleted(store):
    store.set_aliases(TAG, ["田中りんご", "佐藤こむぎ"], real_name="佐藤こむぎ")

    store.set_aliases(TAG, ["佐藤こむぎ", "Sato Komugi"])
    assert store.get_real_name(TAG) == "佐藤こむぎ"

    store.set_aliases(TAG, ["Sato Komugi"])
    assert store.get_real_name(TAG) is None


def test_real_name_can_be_the_tag_name_and_changed(store):
    store.set_aliases(TAG, ["田中りんご"])

    store.set_real_name(TAG, "tanaka ringo")
    assert store.get_real_name(TAG) == "Tanaka Ringo"
    store.set_real_name(TAG, "田中りんご")
    assert store.get_real_name(TAG) == "田中りんご"
    store.set_real_name(TAG, None)
    assert store.get_real_name(TAG) is None
    with pytest.raises(ValueError):
        store.set_real_name(TAG, "Somebody else")


def test_invalid_aliases_are_rejected(store):
    with pytest.raises(AliasError):
        store.set_aliases(TAG, ["Ringo/Tanaka"])
    assert store.get_aliases(TAG) == []


def test_empty_aliases_delete_the_record(store):
    store.set_aliases(TAG, ["田中りんご"])
    store.set_aliases(TAG, [])

    assert store.all_aliases() == {}


def test_deleting_the_information_keeps_the_aliases(store):
    store.save_info(TAG, "# Ringo")
    store.set_aliases(TAG, ["田中りんご"])

    store.delete_tag(TAG)

    assert not store.has_info(TAG)
    assert store.get_aliases(TAG) == ["田中りんご"]
    assert store.delete_aliases(TAG)
    assert store.get_aliases(TAG) == []


def test_find_by_alias(store):
    store.save_info(TAG, "# Ringo")
    store.save_info("Person/Yamada Hanako", "# Hanako")
    store.set_aliases(TAG, ["佐藤こむぎ"])

    assert store.tags_with_info("こむぎ") == [TAG]
    assert store.tags_with_info("yamada") == ["Person/Yamada Hanako"]


def test_rename_moves_the_aliases_with_the_tag(store):
    store.set_aliases("Person/Ana", ["Anita"], real_name="Ana")
    store.set_aliases("Person/Ana/Work", ["Office Ana"])

    store.rename_tag_prefix("Person/Ana", "Person/Ana García")

    assert store.all_aliases() == {
        "Person/Ana García": (["Anita"], "Ana García"),
        "Person/Ana García/Work": (["Office Ana"], None),
    }


def test_rename_can_keep_the_old_name_as_an_alias(store):
    store.set_aliases("Person/Ana", ["Anita"], real_name="Ana")

    store.rename_tag_prefix("Person/Ana", "Person/Ana López", keep_old_name=True)

    assert store.get_aliases("Person/Ana López") == ["Anita", "Ana"]
    assert store.get_real_name("Person/Ana López") == "Ana"

    # Without aliases yet.
    store.rename_tag_prefix("Person/Rosa", "Person/Rosa Vidal", keep_old_name=True)
    assert store.get_aliases("Person/Rosa Vidal") == ["Rosa"]


def test_renaming_to_an_alias_makes_it_the_tag_name(store):
    store.set_aliases(TAG, ["田中りんご", "佐藤こむぎ"], real_name="佐藤こむぎ")

    store.rename_tag_prefix(TAG, "Person/佐藤こむぎ", keep_old_name=True)

    new_tag = "Person/佐藤こむぎ"
    assert store.get_aliases(new_tag) == ["田中りんご", "Tanaka Ringo"]
    assert store.get_real_name(new_tag) == "佐藤こむぎ"


def test_merge_shared_document(store):
    store.save_info("Person/Yamada Hanako", "# Hanako")
    store.associate("Person/日本/山田はなこ", "Person/Yamada Hanako")
    store.set_aliases("Person/日本/山田はなこ", ["Hana-chan"], real_name="山田はなこ")

    store.merge_tag("Person/日本/山田はなこ", "Person/Yamada Hanako")

    assert not store.has_info("Person/日本/山田はなこ")
    assert store.get_info("Person/Yamada Hanako") == "# Hanako"
    assert store.all_aliases() == {
        "Person/Yamada Hanako": (["Hana-chan", "山田はなこ"], "山田はなこ")}


def test_merge_moves_the_document_of_the_source(store):
    store.save_info("Person/Anita", "# Anita")

    store.merge_tag("Person/Anita", "Person/Ana García")

    assert store.get_info("Person/Ana García") == "# Anita"
    assert not store.has_info("Person/Anita")
    assert store.get_aliases("Person/Ana García") == ["Anita"]


@pytest.mark.parametrize("choice, expected", [
    ("destination", "# Ana"),
    ("source", "# Anita"),
    ("join", "# Ana\n\n---\n\n# Anita"),
])
def test_merge_different_documents(store, choice, expected):
    store.save_info("Person/Ana García", "# Ana")
    store.save_info("Person/Anita", "# Anita")

    with pytest.raises(TagInformationConflict):
        store.merge_tag("Person/Anita", "Person/Ana García")
    assert store.has_info("Person/Anita")

    store.merge_tag("Person/Anita", "Person/Ana García", information=choice)

    assert store.get_info("Person/Ana García") == expected
    assert not store.has_info("Person/Anita")
    # The document no tag refers to any more is deleted.
    assert len(store.tags_with_info()) == 1
    with store.env.begin(db=store.information_db) as txn:
        assert txn.stat(store.information_db)["entries"] == 1


def test_merge_keeps_the_real_name_of_the_destination(store):
    store.set_aliases("Person/Ana García", ["Ana G."], real_name="Ana García")
    store.set_aliases("Person/Anita", ["Nita"], real_name="Nita")

    store.merge_tag("Person/Anita", "Person/Ana García")

    assert store.get_aliases("Person/Ana García") == ["Ana G.", "Nita", "Anita"]
    assert store.get_real_name("Person/Ana García") == "Ana García"


def test_merge_takes_the_real_name_of_the_source_when_none_is_marked(store):
    store.set_aliases("Person/Anita", ["Nita"], real_name="Nita")

    store.merge_tag("Person/Anita", "Person/Ana García")

    assert store.get_real_name("Person/Ana García") == "Nita"


def test_merge_moves_the_descendants(store):
    store.save_info("Person/Anita/Work", "# Work")
    store.set_aliases("Person/Anita/Work", ["Office"])

    store.merge_tag("Person/Anita", "Person/Ana García")

    assert store.get_info("Person/Ana García/Work") == "# Work"
    assert store.get_aliases("Person/Ana García/Work") == ["Office"]
