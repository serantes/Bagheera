from types import MethodType, SimpleNamespace

import pytest
from PySide6.QtGui import QStandardItem, QStandardItemModel

from bagheeraview.core import constants
from bagheeraview.core.app import (
    MainWindow, ThumbnailSortFilterProxyModel, VIEW_MODE_TAG_KEYS)
from bagheeraview.core.constants import (
    ITEM_TYPE_ROLE, PATH_ROLE, TAGS_ROLE)
from bagheeraview.core.i18n import i18nc
from bagheeraview.core.settings import SettingsDialog


def _tag_window(roots=("Person",)):
    window = SimpleNamespace(
        proxy_model=SimpleNamespace(
            group_by_folder=False,
            group_by_day=False,
            group_by_week=False,
            group_by_month=False,
            group_by_year=False,
            group_by_rating=False,
            group_by_tags="person_tags",
            group_tag_roots=tuple(roots),
        ),
        sort_combo=SimpleNamespace(currentText=lambda: i18nc("@item:inlistbox", "Date ↑")),
        _group_info_cache={},
        _tag_group_cache={},
    )
    for name in ("_get_group_info", "_tag_group_criteria",
                 "_is_reverse_group_order", "_timeline_group_label"):
        setattr(window, name, MethodType(getattr(MainWindow, name), window))
    window._tag_group_info = MainWindow._tag_group_info
    return window


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        (["Person/Juan"], "Person/Juan"),
        (["Person/María", "Person/Juan"], "Person/Juan + Person/María"),
        (["Person", "Person/Family", "Person/Family/Juan"],
         "Person/Family/Juan"),
        (["Person"], "Person"),
        (["Person/Juan", "Pet/Rex", "Holidays"], "Person/Juan"),
        (["Pet/Rex"], i18nc("@label", "Unclassified")),
        ([], i18nc("@label", "Unclassified")),
        (None, i18nc("@label", "Unclassified")),
        (["Personal/Juan"], i18nc("@label", "Unclassified")),
    ],
)
def test_tag_group_uses_deepest_tag_combination(tags, expected):
    window = _tag_window()

    assert window._get_group_info("/a.jpg", 1, 0, tags)[1] == expected


def test_tag_group_shows_root_for_every_configured_root():
    window = _tag_window(roots=("Person", "People"))

    assert window._get_group_info(
        "/a.jpg", 1, 0, ["People/Juan", "Person/Juan"])[1] == \
        "People/Juan + Person/Juan"


def test_tag_groups_sort_alphabetically_with_unclassified_last():
    window = _tag_window()
    groups = [
        ["Person/maría"],
        [],
        ["Person/Juan", "Person/María"],
        ["Person"],
        ["Person/Juan"],
        ["Person/ana"],
    ]

    infos = sorted(window._get_group_info("/a.jpg", 1, 0, tags)
                   for tags in groups)

    assert [name for _key, name in infos] == [
        "Person",
        "Person/ana",
        "Person/Juan",
        "Person/Juan + Person/María",
        "Person/maría",
        i18nc("@label", "Unclassified"),
    ]
    assert window._is_reverse_group_order() is False


def test_tag_groups_differing_only_in_case_stay_separate():
    window = _tag_window()

    first = window._get_group_info("/a.jpg", 1, 0, ["Person/juan"])
    second = window._get_group_info("/b.jpg", 1, 0, ["Person/Juan"])

    assert first[0] != second[0]
    assert first[1] != second[1]


@pytest.mark.parametrize(
    ("group_name", "label"),
    [
        ("Person/Family/Juan", "Juan"),
        ("Person/Juan + Person/María + Person/Ana", "Juan +2"),
        (i18nc("@label", "Unclassified"), i18nc("@label", "Unclassified")),
    ],
)
def test_tag_group_timeline_label(group_name, label):
    assert _tag_window()._timeline_group_label(group_name) == label


def test_apply_group_mode_sets_tag_roots(monkeypatch):
    monkeypatch.setattr(constants, "APP_CONFIG", {"pet_tags": "Pet, Animal"})
    proxy = SimpleNamespace()
    values = ["flat", "folder", "day", "week", "month", "year", "rating",
              *VIEW_MODE_TAG_KEYS]
    window = SimpleNamespace(
        proxy_model=proxy,
        view_mode_combo=SimpleNamespace(itemData=lambda index: values[index]))

    MainWindow._apply_group_mode(window, values.index("tags_pet"))

    assert proxy.group_by_tags == "pet_tags"
    assert proxy.group_tag_roots == ("Pet", "Animal")
    assert not proxy.group_by_folder and not proxy.group_by_rating

    MainWindow._apply_group_mode(window, values.index("rating"))

    assert proxy.group_by_rating
    assert proxy.group_by_tags is None
    assert proxy.group_tag_roots == ()


def test_collapsed_tag_group_hides_its_thumbnails(qapp):
    window = _tag_window()
    proxy = ThumbnailSortFilterProxyModel()
    proxy.main_win = window
    proxy.group_by_tags = "person_tags"
    proxy.group_tag_roots = ("Person",)
    window.proxy_model = proxy
    source = QStandardItemModel()
    for path, tags in (("/a.jpg", ["Person/Juan"]),
                       ("/b.jpg", ["Person/Juan", "Person/Ana"]),
                       ("/c.jpg", [])):
        item = QStandardItem()
        item.setData(path, PATH_ROLE)
        item.setData("thumbnail", ITEM_TYPE_ROLE)
        item.setData(tags, TAGS_ROLE)
        source.appendRow(item)
    proxy.setSourceModel(source)
    proxy.collapsed_groups = {"Person/Juan"}
    proxy.invalidate()

    visible = [proxy.index(row, 0).data(PATH_ROLE)
               for row in range(proxy.rowCount())]
    assert visible == ["/b.jpg", "/c.jpg"]


# --- region root configuration -------------------------------------------

def test_get_region_roots_uses_defaults_and_first_owner():
    config = {"person_tags": "Person, Pet", "pet_tags": ""}

    assert constants.get_region_roots("person_tags", config) == [
        "Person", "Pet"]
    # The default "Pet" root is already owned by the person type.
    assert constants.get_region_roots("pet_tags", config) == []
    assert constants.get_region_roots("body_tags", config) == ["Body"]


def test_get_region_roots_follow_setting_changes():
    """The roots are cached by the values of the settings."""
    config = {"person_tags": "People"}
    assert constants.get_region_roots("person_tags", config) == ["People"]
    roots = constants.get_region_roots("person_tags", config)
    roots.append("Changed")  # Callers get their own list.
    assert constants.get_region_roots("person_tags", config) == ["People"]
    config["person_tags"] = "Folk"
    assert constants.get_region_roots("person_tags", config) == ["Folk"]
    # A value that cannot be hashed is not cached, but still read.
    assert constants.get_region_roots(
        "body_tags", {"person_tags": ["x"]}) == ["Body"]


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({"person_tags": "Person", "pet_tags": "Pet"}, None),
        ({"person_tags": "Person, Thing", "object_tags": "Thing"},
         ("Thing", "person_tags", "object_tags")),
        # An empty setting means its default root.
        ({"person_tags": "Pet", "pet_tags": ""},
         ("Pet", "person_tags", "pet_tags")),
        # Repeating a root inside one type is not a conflict.
        ({"person_tags": "Person, Person"}, None),
    ],
)
def test_find_duplicate_region_root(values, expected):
    assert constants.find_duplicate_region_root(values) == expected


def test_remove_duplicate_region_roots_keeps_first_type():
    config = {"person_tags": "Person, Thing", "object_tags": "Thing, Object",
              "landmark_tags": "Thing"}

    removed = constants.remove_duplicate_region_roots(config)

    assert config == {"person_tags": "Person, Thing",
                      "object_tags": "Object", "landmark_tags": ""}
    assert removed == [("Thing", "object_tags"), ("Thing", "landmark_tags")]


def test_settings_reject_root_in_two_region_types(monkeypatch):
    class Edit:
        def __init__(self, text):
            self._text = text
            self.focused = False

        def text(self):
            return self._text

        def setFocus(self):
            self.focused = True

    dialog = SimpleNamespace(
        person_tags_edit=Edit("Person"),
        pet_tags_edit=Edit("Pet"),
        body_tags_edit=Edit("Person"),
        object_tags_edit=Edit(""),
        landmark_tags_edit=Edit(""),
    )
    warnings = []
    monkeypatch.setattr(
        "bagheeraview.core.settings.QMessageBox.warning",
        lambda _parent, title, text: warnings.append((title, text)))

    assert SettingsDialog._validate_region_root_tags(dialog) is False
    assert dialog.body_tags_edit.focused
    assert len(warnings) == 1 and "'Person'" in warnings[0][1]

    dialog.body_tags_edit = Edit("Body")
    assert SettingsDialog._validate_region_root_tags(dialog) is True
