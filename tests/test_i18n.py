"""Tests for the KDE-style translation helpers and the gettext catalogs."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from bagheeraview.core import i18n
from bagheeraview.core.i18n import i18n as i18n_text, i18nc, i18ncp, i18np

REPO = Path(__file__).resolve().parent.parent
LANGUAGES = ("es", "gl")
DOMAINS = ("bagheeraview", "bagheeragui", "bagheerasearch")
XGETTEXT_KEYWORDS = ["-ki18n:1", "-ki18nc:1c,2", "-ki18np:1,2", "-ki18ncp:1c,2,3",
                     "-kkli18n:1", "-kkli18nc:1c,2", "-kkli18np:1,2", "-kkli18ncp:1c,2,3"]


def test_placeholders_are_replaced_in_order():
    assert i18n_text("%2 of %1", 10, 3) == "3 of 10"
    assert i18nc("@info", "Copied %1 to %2", "a.jpg", "/tmp") == \
        "Copied a.jpg to /tmp"


def test_placeholders_without_arguments_are_kept():
    assert i18nc("@info", "%1 and %3", "x") == "x and %3"
    assert i18nc("@label", "Opacity: 50%") == "Opacity: 50%"


def test_substituted_values_are_not_expanded_again():
    assert i18nc("@info", "%1 %2", "%2", "b") == "%2 b"


def test_plural_forms_use_the_number_as_first_placeholder():
    assert i18np("%1 image", "%1 images", 1) == "1 image"
    assert i18np("%1 image", "%1 images", 3) == "3 images"
    assert i18ncp("@label", "%2 - %1 image", "%2 - %1 images", 2, "May") == \
        "May - 2 images"


def test_empty_text_is_not_looked_up(ui_language):
    ui_language("es")
    # gettext would return the catalog header for an empty msgid.
    assert i18nc("@label", "") == ""
    assert i18n_text("") == ""


@pytest.mark.parametrize(("language", "expected"), [
    ("en", "Cancel"), ("es", "Cancelar"), ("gl", "Cancelar"),
    ("es_ES", "Cancelar"), ("system", None),
])
def test_set_language_selects_catalog(ui_language, monkeypatch, language,
                                      expected):
    monkeypatch.setenv("LANGUAGE", "gl")
    ui_language(language)
    text = i18nc("@action:button", "Cancel")
    assert text == (expected or "Cancelar")


def test_plural_translation(ui_language):
    ui_language("es")
    assert i18ncp("@label %2 is the group name", "%2 - %1 image",
                  "%2 - %1 images", 1, "Mayo") == "Mayo - 1 foto"
    assert i18ncp("@label %2 is the group name", "%2 - %1 image",
                  "%2 - %1 images", 5, "Mayo") == "Mayo - 5 fotos"


def test_unknown_language_falls_back_to_english(ui_language):
    ui_language("xx")
    assert i18nc("@action:button", "Cancel") == "Cancel"
    assert i18n.current_language() == "en"


def _msgfmt_statistics(po_file):
    """Check a .po file with msgfmt and return its statistics line."""
    stats = subprocess.run(
        ["msgfmt", "--check", "--statistics", "-o", "/dev/null", str(po_file)],
        capture_output=True, text=True, check=True).stderr
    return stats


@pytest.fixture(scope="module")
def templates(tmp_path_factory):
    """Extract the .pot templates with the KDE keywords (like Messages.sh)."""
    if shutil.which("xgettext") is None:
        pytest.skip("xgettext (gettext-tools) is not installed")
    podir = tmp_path_factory.mktemp("pot")
    xgettext = " ".join(["xgettext", "--from-code=UTF-8", *XGETTEXT_KEYWORDS])
    subprocess.run(["bash", str(REPO / "Messages.sh")], check=True,
                   env={"PATH": "/usr/bin:/bin", "XGETTEXT": xgettext,
                        "podir": str(podir)})
    return podir


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("domain", DOMAINS)
def test_catalog_translates_every_message(templates, tmp_path, domain,
                                          language):
    """Every message in the code has a non-fuzzy translation."""
    po_file = REPO / "po" / language / f"{domain}.po"
    merged = tmp_path / f"{domain}.po"
    subprocess.run(["msgmerge", "--quiet", "--no-fuzzy-matching", "-o",
                    str(merged), str(po_file), str(templates / f"{domain}.pot")],
                   check=True)
    stats = _msgfmt_statistics(merged)
    assert "untranslated" not in stats and "fuzzy" not in stats, stats


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("domain", DOMAINS)
def test_catalog_keeps_placeholders(compiled_catalogs, domain, language):
    """Translations use the same %N placeholders as the English text."""
    import gettext

    mo_file = compiled_catalogs / language / "LC_MESSAGES" / f"{domain}.mo"
    with open(mo_file, "rb") as handle:
        catalog = gettext.GNUTranslations(handle)._catalog

    def placeholders(text):
        return set(re.findall(r"%\d", text))

    for key, translation in catalog.items():
        msgid, plural_index = (key if isinstance(key, tuple) else (key, None))
        if not msgid:
            continue
        forms = msgid.split("\x04")[-1].split("\x00")
        expected = placeholders(forms[-1] if plural_index else forms[0])
        if plural_index == 0:
            # The singular form may omit the number placeholder.
            assert placeholders(translation) <= expected, (msgid, translation)
        else:
            assert placeholders(translation) == expected, (msgid, translation)


def test_lazy_strings_keep_english_value_and_translate_on_demand(ui_language):
    import json

    from bagheeraview.core.i18n import kli18nc, translated

    text = kli18nc("@action shortcut description", "Set rating to %1", 3)
    ui_language("es")
    # The value (what gets stored in the configuration) stays in English.
    assert text == "Set rating to 3"
    assert json.dumps([text]) == '["Set rating to 3"]'
    assert text.to_string() == "Establecer valoración a 3"
    assert translated(text) == "Establecer valoración a 3"
    assert translated("plain") == "plain"


def test_shortcut_dialog_shows_translated_actions_and_categories(
        ui_language, qapp_instance):
    from PySide6.QtCore import Qt

    from bagheeraview.core.app import ShortcutHelpDialog
    from bagheeraview.core.constants import DIALOG_ACTIONS, GLOBAL_ACTIONS

    action = "quit_app"
    # Descriptions and categories are stored in English (as in the config).
    global_shortcuts = {
        (int(Qt.Key_Q), Qt.ControlModifier):
            (action, False, str(GLOBAL_ACTIONS[action][0]), "Global"),
    }
    viewer_shortcuts = {(int(Qt.Key_F11), Qt.NoModifier):
                        ("fullscreen", "Toggle Fullscreen")}
    dialog_shortcuts = {"dup_skip": (int(Qt.Key_S), Qt.NoModifier)}
    assert "dup_skip" in DIALOG_ACTIONS

    ui_language("gl")
    dialog = ShortcutHelpDialog(global_shortcuts, viewer_shortcuts,
                                dialog_shortcuts, None)
    texts = {dialog.table.item(row, 0).text()
             for row in range(dialog.table.rowCount())
             if dialog.table.item(row, 0)}
    assert {"Saír da aplicación", "Pantalla completa si/non", "Omitir",
            "Global", "Visor", "Duplicados"} <= texts
    dialog.deleteLater()


@pytest.fixture
def qapp_instance():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])
