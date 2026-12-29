from PySide6.QtTest import QTest
import base64

from PySide6.QtWidgets import QMessageBox
import pytest
from PySide6.QtWidgets import QApplication

from bagheeraview.core import md_editor, wikipedia_summary
# The editor and the Wikipedia selector translate with the bagheerainfo domain.
from bagheerainfo.gui.i18n import i18nc


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def test_wikipedia_action_uses_last_tag_segment_and_replaces_text(
        qapp, monkeypatch):
    calls = []

    def select_summary(query, parent=None):
        calls.append((query, parent))
        return "# Tokyo\n\nA summary."

    monkeypatch.setattr(
        md_editor, "select_wikipedia_summary", select_summary
    )
    monkeypatch.setattr(
        QMessageBox, "exec",
        lambda dialog: (dialog.buttons()[0].click(), 0)[1],
    )
    editor = md_editor.MarkdownEditorWidget(
        tag="Travel/Xapón/Tokyo", template_text="Original"
    )

    editor.wikipedia_action.trigger()

    assert calls == [("Tokyo", editor)]
    assert editor.get_markdown_text() == "# Tokyo\n\nA summary."


def test_wikipedia_action_appends_when_user_selects_append(
        qapp, monkeypatch):
    monkeypatch.setattr(
        md_editor, "select_wikipedia_summary",
        lambda *_args, **_kwargs: "# Tokyo\n\nA summary.",
    )
    monkeypatch.setattr(
        QMessageBox, "exec",
        lambda dialog: (
            next(button for button in dialog.buttons()
                 if button.text() == i18nc("@label", "Append")).click(),
            0,
        )[1],
    )
    editor = md_editor.MarkdownEditorWidget(
        tag="Travel/Xapón/Tokyo", template_text="Existing text"
    )

    editor.wikipedia_action.trigger()

    assert editor.get_markdown_text() == (
        "Existing text\n\n# Tokyo\n\nA summary."
    )


def test_wikipedia_action_cancel_keeps_existing_text(qapp, monkeypatch):
    monkeypatch.setattr(
        md_editor, "select_wikipedia_summary",
        lambda *_args, **_kwargs: "# Tokyo\n\nA summary.",
    )
    monkeypatch.setattr(
        QMessageBox, "exec",
        lambda dialog: (
            next(button for button in dialog.buttons()
                 if button.text() == i18nc("@label", "Cancel")).click(),
            0,
        )[1],
    )
    editor = md_editor.MarkdownEditorWidget(
        tag="Travel/Xapón/Tokyo", template_text="Existing text"
    )

    editor.wikipedia_action.trigger()

    assert editor.get_markdown_text() == "Existing text"


def test_wikipedia_action_keeps_text_when_selection_is_empty(
        qapp, monkeypatch):
    monkeypatch.setattr(
        md_editor, "select_wikipedia_summary", lambda *_args, **_kwargs: ""
    )
    editor = md_editor.MarkdownEditorWidget(
        tag="Travel/Xapón/Tokyo", template_text="Original"
    )

    editor.wikipedia_action.trigger()

    assert editor.get_markdown_text() == "Original"


def test_mode_button_matches_save_button_size(qapp):
    editor = md_editor.MarkdownEditorWidget(template_text="")
    save_button = editor.toolbar.widgetForAction(editor.save_action)
    mode_button = editor.toolbar.widgetForAction(editor.mode_btn)

    assert mode_button.sizeHint() == save_button.sizeHint()
    assert mode_button.size() == save_button.size()


def test_wikipedia_action_is_disabled_without_tag(qapp):
    editor = md_editor.MarkdownEditorWidget(template_text="")

    assert not editor.wikipedia_action.isEnabled()


def test_wikimedia_image_is_loaded_in_view_but_not_editor(
        qapp, monkeypatch):
    image = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
        "/x8AAwMCAO+/r9sAAAAASUVORK5CYII="
    )
    markdown = (
        "![Tokyo](https://upload.wikimedia.org/example.png)\n\nTokyo"
    )
    calls = []

    def fetch(url):
        calls.append(url)
        return image

    monkeypatch.setattr(md_editor, "fetch_image", fetch)
    monkeypatch.setattr(md_editor, "_IMAGE_CACHE", {})
    editor = md_editor.MarkdownEditorWidget(template_text=markdown)

    # Downloaded in the background, then the view is re-rendered
    for _ in range(200):
        if "data:image/png;base64," in editor.text_area.viewer.toHtml():
            break
        QTest.qWait(10)
    assert calls == ["https://upload.wikimedia.org/example.png"]
    assert "data:image/png;base64," in editor.text_area.viewer.toHtml()
    assert editor.get_markdown_text() == markdown

    editor.toggle_mode()
    assert editor.text_area.editor.toPlainText() == markdown
    assert "data:image/png" not in editor.text_area.editor.toPlainText()

    # Back to the view: served from the cache, not downloaded again
    editor.toggle_mode()
    assert "data:image/png;base64," in editor.text_area.viewer.toHtml()
    assert calls == ["https://upload.wikimedia.org/example.png"]


@pytest.mark.parametrize("language", ["en", "es", "gl"])
def test_wikipedia_selector_ui_is_translated(language, ui_language, qapp):
    ui_language(language)
    dialog = wikipedia_summary.WikipediaSelectorDialog()

    expected = {
        "en": ("Wikipedia Article Selector", "Search", "Cancel"),
        "es": ("Selector de artículos de Wikipedia", "Buscar", "Cancelar"),
        "gl": ("Selector de artigos da Wikipedia", "Buscar", "Cancelar"),
    }[language]
    assert (dialog.windowTitle(), dialog.search_button.text(),
            dialog.cancel_button.text()) == expected
    assert dialog.query_input.placeholderText() == i18nc(
        "@info:placeholder", "Enter search query...")
    assert [
        dialog.table.horizontalHeaderItem(i).text() for i in range(2)
    ] == [
        i18nc("@title:column", "Language"),
        i18nc("@title:column", "Title"),
    ]


PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
    "/x8AAwMCAO+/r9sAAAAASUVORK5CYII=")


def _wait_until(condition):
    for _ in range(200):
        if condition():
            return
        QTest.qWait(10)
    assert condition()


@pytest.mark.parametrize("target, url", [
    ("https://example.com/a.jpg", "https://example.com/a.jpg"),
    ("<https://example.com/a.jpg>", "https://example.com/a.jpg"),
    ("https://example.com/a_(2).jpg", "https://example.com/a_(2).jpg"),
    ('https://example.com/a.jpg "Title"', "https://example.com/a.jpg"),
    ("<https://example.com/a b.jpg>", "https://example.com/a%20b.jpg"),
    ("https://example.com/ñ%20.jpg", "https://example.com/%C3%B1%20.jpg"),
])
def test_images_of_any_site_are_loaded(qapp, monkeypatch, target, url):
    calls = []
    monkeypatch.setattr(
        md_editor, "fetch_image", lambda asked: calls.append(asked) or PNG)
    monkeypatch.setattr(md_editor, "_IMAGE_CACHE", {})
    editor = md_editor.MarkdownEditorWidget(
        template_text=f"![Photo]({target})")

    _wait_until(lambda: "data:image/png;base64,"
                in editor.text_area.viewer.toHtml())
    assert calls == [url]


def test_a_failed_image_is_reported_and_tried_again(qapp, monkeypatch):
    answers = {
        "https://example.com/good.png": [PNG],
        "https://example.com/page.png": [b"<html>Denied</html>", PNG],
        "https://example.com/bad.png": [
            md_editor.WikipediaError("HTTP 403"), PNG],
    }
    calls = []

    def fetch(url):
        calls.append(url)
        answer = answers[url].pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(md_editor, "fetch_image", fetch)
    monkeypatch.setattr(md_editor, "_IMAGE_CACHE", {})
    area = md_editor.DualModeMarkdownWidget()
    errors = []
    area.image_load_failed.connect(errors.append)
    area.set_markdown_text("\n\n".join(f"![x]({url})" for url in answers))

    _wait_until(lambda: len(errors) == 2)
    QTest.qWait(50)
    # The render that follows the good one does not ask for the others.
    assert len(calls) == 3
    assert area.viewer.toHtml().count("data:image/png") == 1

    area.set_view_mode()
    _wait_until(lambda: area.viewer.toHtml().count("data:image/png") == 3)
    assert len(calls) == 5
