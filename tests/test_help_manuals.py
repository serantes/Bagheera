"""User manuals of the Help menus: finding them and showing them."""
import re

import pytest
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from bagheerainfo.gui import help as manual_help
from bagheerainfo.gui.help import (
    IMAGE_VIEWER, MANAGER, SEARCH, TAGS, ManualDialog, find_manual,
    heading_anchor, show_manual)

MANUAL = """# Manual

See [the second part](#2-segunda-parte) and [the other](Other%20(en).md#start).

## 1. Primera parte

![Picture](Picture%20(en).png)

## 2. Segunda parte

Text.
"""


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def doc_dir(tmp_path, monkeypatch):
    """A folder of manuals of the test, searched before the others."""
    folder = tmp_path / "doc"
    folder.mkdir()
    monkeypatch.setenv(manual_help.DOC_DIR_ENV, str(folder))
    monkeypatch.setattr(manual_help, "SOURCE_DOC_DIR", tmp_path / "none")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_DATA_DIRS", str(tmp_path / "data-dirs"))
    return folder


@pytest.mark.parametrize("application", [MANAGER, IMAGE_VIEWER, SEARCH, TAGS])
@pytest.mark.parametrize("language", ["en", "es", "gl"])
def test_every_manual_of_the_source_tree_is_found(application, language):
    path = find_manual(application, language)
    assert path is not None and path.is_file()
    assert f"({language})" in path.name


def test_the_language_is_reduced_and_english_is_the_fallback(doc_dir):
    (doc_dir / "Bagheera Manager User Manual (en).md").write_text("# en")
    (doc_dir / "Manual de uso de Bagheera Manager (gl).md").write_text("# gl")
    assert find_manual(MANAGER, "gl_ES.UTF-8").name.endswith("(gl).md")
    assert find_manual(MANAGER, "fr").name.endswith("(en).md")
    assert find_manual(MANAGER, None).name.endswith("(en).md")
    assert find_manual(SEARCH, "es") is None


def test_installed_manuals_are_found(tmp_path, monkeypatch):
    installed = tmp_path / "share" / "bagheera" / "doc"
    installed.mkdir(parents=True)
    (installed / "Manual de uso de Bagheera Search (es).md").write_text("# es")
    monkeypatch.delenv(manual_help.DOC_DIR_ENV, raising=False)
    monkeypatch.setattr(manual_help, "SOURCE_DOC_DIR", tmp_path / "none")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_DATA_DIRS", f"{tmp_path / 'other'}:{tmp_path / 'share'}")
    assert find_manual(SEARCH, "es") == installed / "Manual de uso de Bagheera Search (es).md"


def test_heading_anchors_are_those_of_github():
    assert heading_anchor("8. Pestaña Etiquetas") == "8-pestaña-etiquetas"
    assert heading_anchor("Undo, export & import") == "undo-export--import"


def test_dialog_shows_the_manual_and_follows_its_links(app, doc_dir, monkeypatch):
    manual = doc_dir / "Bagheera Manager User Manual (en).md"
    manual.write_text(MANUAL, encoding="utf-8")
    (doc_dir / "Other (en).md").write_text("# Start\n\nOther manual.\n", encoding="utf-8")
    opened = []
    monkeypatch.setattr(manual_help.QDesktopServices, "openUrl", opened.append)
    dialog = ManualDialog(manual, "Help")
    browser = dialog.browser
    assert "Segunda parte" in browser.toPlainText()

    browser.anchorClicked.emit(QUrl("#2-segunda-parte"))
    assert browser.textCursor().block().text() == "2. Segunda parte"
    assert not dialog.scroll_to_section("missing")

    browser.anchorClicked.emit(QUrl("Other%20(en).md#start"))
    assert "Other manual." in browser.toPlainText()
    browser.anchorClicked.emit(QUrl("https://example.org/"))
    assert opened == [QUrl("https://example.org/")]
    dialog.deleteLater()


def _sections(item):
    """Return the texts of a section and of those inside it, nested."""
    return item.text(0), [_sections(item.child(row)) for row in range(item.childCount())]


SEARCHED = """# Manual

## 1. Búsqueda

The first search: a year is un año.

### 1.1. Results

Summer is verano.

""" + "Some text.\n\n" * 80 + """## 2. Settings

The second busqueda, and the PRICE (in €).

""" + "Some text.\n\n" * 80


@pytest.fixture
def searched(app, doc_dir):
    """The window of a manual that is longer than the view."""
    manual = doc_dir / "Bagheera Manager User Manual (en).md"
    manual.write_text(SEARCHED, encoding="utf-8")
    dialog = ManualDialog(manual, "Help")
    dialog.show()
    app.processEvents()
    yield dialog
    dialog.close()
    dialog.deleteLater()
    app.processEvents()


def _found(dialog):
    cursor = dialog.browser.textCursor()
    return cursor.selectedText(), cursor.block().text()


def test_contents_have_the_sections_and_go_to_them(searched):
    contents = searched.contents
    assert contents.topLevelItemCount() == 1
    root = contents.topLevelItem(0)
    assert _sections(root) == ("Manual", [
        ("1. Búsqueda", [("1.1. Results", [])]), ("2. Settings", [])])
    assert root.isExpanded() and not root.child(0).isExpanded()

    bar = searched.browser.verticalScrollBar()
    assert bar.value() == 0
    contents.itemClicked.emit(root.child(1), 0)
    assert bar.value() > 0
    assert searched.browser.textCursor().block().text() == "2. Settings"
    # The heading is left at the top of the view.
    assert searched.browser.cursorRect().top() == 0
    contents.itemActivated.emit(root, 0)
    assert searched.browser.textCursor().block().text() == "Manual"


def test_contents_change_with_the_manual(searched, doc_dir):
    (doc_dir / "Other (en).md").write_text("# Start\n\n## End\n", encoding="utf-8")
    searched.browser.anchorClicked.emit(QUrl("Other%20(en).md#end"))
    assert _sections(searched.contents.topLevelItem(0)) == ("Start", [("End", [])])
    assert searched.contents.topLevelItemCount() == 1
    assert searched.browser.textCursor().block().text() == "End"
    assert not searched.scroll_to_section("2-settings")


def test_enter_finds_the_matches_in_turn(searched):
    QTest.keyClicks(searched.search, "busqueda")
    QTest.keyClick(searched.search, Qt.Key_Return)
    assert _found(searched) == ("Búsqueda", "1. Búsqueda")
    QTest.keyClick(searched.search, Qt.Key_Return)
    second = ("busqueda", "The second busqueda, and the PRICE (in €).")
    assert _found(searched) == second
    assert searched.browser.verticalScrollBar().value() > 0
    # After the last one, the first one again, and the other way round.
    searched.find_next()
    assert _found(searched) == ("Búsqueda", "1. Búsqueda")
    searched.find_previous()
    assert _found(searched) == second
    searched.find_previous()
    assert _found(searched) == ("Búsqueda", "1. Búsqueda")
    assert searched.isVisible()


def test_a_letter_typed_with_its_accent_is_only_found_with_it(searched):
    searched.search.setText("año")
    for _ in range(2):
        searched.find_next()
        assert _found(searched) == ("año", "The first search: a year is un año.")
    searched.search.setText("price (IN €)")
    searched.find_next()
    assert _found(searched)[0] == "PRICE (in €)"


def test_a_text_that_is_not_found_leaves_the_manual_where_it_was(searched):
    searched.scroll_to_section("2-settings")
    bar = searched.browser.verticalScrollBar()
    place = bar.value(), searched.browser.textCursor().position()
    for text in ("", "missing", "(missing", "["):
        searched.search.setText(text)
        searched.find_next()
        searched.find_previous()
        assert (bar.value(), searched.browser.textCursor().position()) == place


def test_shortcuts_of_the_search(app, searched):
    searched.activateWindow()
    searched.search.setText("busqueda")
    searched.browser.setFocus()
    app.processEvents()
    QTest.keyClick(searched, Qt.Key_F3)
    assert _found(searched) == ("Búsqueda", "1. Búsqueda")
    QTest.keyClick(searched, Qt.Key_F3, Qt.ShiftModifier)
    assert _found(searched)[0] == "busqueda"
    QTest.keyClick(searched, Qt.Key_F, Qt.ControlModifier)
    assert searched.search.hasFocus()
    assert searched.search.selectedText() == "busqueda"


def test_wide_pictures_fit_in_the_view(app, doc_dir):
    image = QImage(3000, 300, QImage.Format_RGB32)
    image.fill(Qt.red)
    assert image.save(str(doc_dir / "Picture (en).png"))
    manual = doc_dir / "Bagheera Manager User Manual (en).md"
    manual.write_text(MANUAL, encoding="utf-8")
    dialog = ManualDialog(manual, "Help")
    dialog.show()
    app.processEvents()
    assert dialog.browser.document().size().width() <= dialog.browser.viewport().width()
    dialog.close()
    dialog.deleteLater()


@pytest.mark.parametrize("application", [MANAGER, IMAGE_VIEWER, SEARCH, TAGS])
@pytest.mark.parametrize("language", ["en", "es", "gl"])
def test_every_section_linked_in_the_manuals_exists(app, application, language):
    path = find_manual(application, language)
    links = re.findall(r"\]\(#([^)]+)\)", path.read_text(encoding="utf-8"))
    dialog = ManualDialog(path, "Help")
    assert links
    assert [link for link in links if not dialog.scroll_to_section(link)] == []
    assert dialog.contents.topLevelItemCount() == 1
    dialog.deleteLater()


def test_show_manual_reuses_the_window_and_warns_without_manual(app, doc_dir, monkeypatch):
    (doc_dir / "Bagheera Manager User Manual (en).md").write_text(MANUAL, encoding="utf-8")
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args))
    parent = QWidget()
    first = show_manual(parent, MANAGER, "es")
    assert first is not None and first.isVisible()
    assert show_manual(parent, MANAGER, "es") is first
    assert show_manual(parent, SEARCH, "es") is None
    assert len(warnings) == 1
    first.close()
    QApplication.processEvents()
    parent.deleteLater()


def test_about_shows_the_description_and_the_credits(app, monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "about", lambda *args: shown.append(args[1:]))
    manual_help.show_about(None, "Bagheera Tags", "2.0", "A <tag> manager.")
    title, text = shown[0]
    assert title == "About Bagheera Tags"
    assert text.startswith("<b>Bagheera Tags</b> v2.0<br><br>A &lt;tag&gt; manager.<br><br>")
    assert text.endswith("Vibe-coded by Ignacio Serantes (the AI did the typing), but mostly "
                         "thanks to the work of the good people at KDE and Qt.")


def test_menu_button_opens_its_menu_at_once(app):
    from PySide6.QtWidgets import QMenu, QToolButton
    menu = QMenu()
    button = manual_help.menu_button(menu)
    assert button.menu() is menu
    assert button.popupMode() == QToolButton.InstantPopup
    assert button.text() == "…"
