"""Plugins of the information cards: which there are, running them and what
the card does with their answer."""
import os
import shlex
import time

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QToolButton, QWidget
from shiboken6 import Shiboken

from bagheerainfo.core import plugins
from bagheerainfo.core.plugins import (
    CRASHED, FAILED, FOUND, NOT_STARTED, NOTHING, TOO_BIG, Answer)
from bagheerainfo.core.store import TagInformationStore
from bagheerainfo.gui import md_editor, plugin_dialog
from bagheerainfo.gui.card import TagInformationEditor
from bagheerainfo.gui.plugin_dialog import (
    PluginDialog, PluginProcess, select_plugin_text)

HANAKO = "Person/Yamada Hanako"


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """An empty folder of plugins; no plugin is left running."""
    path = tmp_path / "plugins"
    path.mkdir()
    monkeypatch.setattr(plugins, "PLUGINS_DIR", str(path))
    yield path
    _wait(lambda: not plugin_dialog._running)


def _wait(condition, seconds=10):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        QTest.qWait(5)


def _write(folder, name, commands="", first_line="#!/bin/sh\n", mode=0o755):
    """Write a plugin and return it as the list gives it."""
    path = folder / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(first_line + commands + "\n")
    path.chmod(mode)
    return plugins.Plugin(path.stem, str(path), bool(mode & 0o100))


def _run(plugin, name="Ana"):
    """Run a plugin until it ends; return its answer."""
    answers = []
    process = PluginProcess(plugin, name)
    process.done.connect(answers.append)
    process.start()
    _wait(lambda: answers)
    return answers[0]


# --- The list -----------------------------------------------------------

def test_the_list_has_what_can_be_run(folder, tmp_path):
    _write(folder, "b.sh")
    _write(folder, "A.py")
    _write(folder, "C")
    _write(folder, "no permission.sh", mode=0o644)
    outside = _write(tmp_path, "outside.sh")
    (folder / "linked.sh").symlink_to(outside.path)
    # None of these is a plugin.
    _write(folder, ".hidden.sh")
    _write(folder, "b.sh~")
    _write(folder, "notes.txt", first_line="Some notes\n", mode=0o644)
    _write(folder, "lib/helper.sh")
    (folder / "broken.sh").symlink_to(tmp_path / "missing")

    assert [(plugin.name, plugin.runnable) for plugin in plugins.list_plugins()] == [
        ("A", True), ("b", True), ("C", True), ("linked", True),
        ("no permission", False)]


def test_plugins_with_the_same_name_show_their_files(folder):
    for name in ("Movies.sh", "Movies.py", "Books.sh"):
        _write(folder, name)
    assert [plugin.name for plugin in plugins.list_plugins()] == [
        "Books", "Movies.py", "Movies.sh"]


def test_the_folder_may_not_exist(folder):
    folder.rmdir()
    assert plugins.list_plugins() == []
    assert plugins.read_files() == ({}, set(), [])
    assert not folder.exists()


# --- Running them -------------------------------------------------------

@pytest.mark.parametrize("code, output, messages, answer", [
    (0, b"# Ana\n", b"", Answer(FOUND, "# Ana\n")),
    (0, b"# Ana\n", b"old copy\n", Answer(FOUND, "# Ana\n", "old copy")),
    (0, b" \n", b"nobody\n", Answer(NOTHING, messages="nobody")),
    (2, b"# Ana\n", b"no network\n", Answer(FAILED, messages="no network", code=2)),
    # What Windows adds, and what is not UTF-8.
    (0, b"\xef\xbb\xbfa\r\nb\xff", b"", Answer(FOUND, "a\nb\ufffd")),
])
def test_the_exit_code_tells_if_it_failed(code, output, messages, answer):
    assert plugins.read_answer(code, output, messages) == answer


@pytest.mark.parametrize("name", [
    "O'Brien \"x\"; exit 9", "$(exit 9) `exit 9` *", "山田 花子 & Co", "-rf", "a\nb"])
def test_the_name_reaches_the_plugin_as_it_is(folder, name):
    plugin = _write(folder, "Echo.sh", "printf '%s|%s' \"$#\" \"$1\"")
    assert _run(plugin, name) == Answer(FOUND, f"1|{name}")


def test_a_plugin_runs_in_its_folder_and_has_no_input(folder):
    _write(folder, "data.txt", "some data", first_line="", mode=0o644)
    plugin = _write(folder, "Read.sh", "cat data.txt -")
    assert _run(plugin) == Answer(FOUND, "some data\n")


def test_a_pipe_that_is_closed_ends_its_programs(folder):
    """Python ignores SIGPIPE, which the programs it runs must not do."""
    plugin = _write(folder, "Pipe.sh", "yes | head -n 1")
    assert _run(plugin) == Answer(FOUND, "y\n")


def test_what_a_plugin_leaves_running_does_not_hold_the_answer(folder):
    plugin = _write(folder, "Leave.sh", "sleep 3 & echo found")
    start = time.monotonic()
    assert _run(plugin) == Answer(FOUND, "found\n")
    assert time.monotonic() - start < 2


def test_the_plugins_that_fail_say_how(folder):
    failed = _write(folder, "Failed.sh", "echo half; echo 'no network' >&2; exit 3")
    assert _run(failed) == Answer(FAILED, messages="no network", code=3)
    crashed = _run(_write(folder, "Crashed.sh", "kill -KILL $$"))
    assert (crashed.status, crashed.code) == (CRASHED, 9)
    for name, first_line in (("No line.sh", ""),
                             ("Missing.sh", "#!/no/such/program\n"),
                             ("Windows.sh", "#!/bin/sh\r\n")):
        answer = _run(_write(folder, name, "echo x", first_line))
        assert answer.status == NOT_STARTED and answer.messages, name


def test_a_plugin_that_writes_without_end_is_ended(folder, monkeypatch):
    monkeypatch.setattr(plugin_dialog, "_MAX_OUTPUT", 100_000)
    answer = _run(_write(folder, "Endless.sh", "echo start >&2; yes"))
    assert answer == Answer(TOO_BIG, messages="start")


def test_only_the_last_messages_are_kept(folder, monkeypatch):
    monkeypatch.setattr(plugin_dialog, "_MAX_MESSAGES", 10)
    answer = _run(_write(folder, "Talks.sh", "seq 1 5000 >&2; echo end >&2; exit 1"))
    assert answer.messages == "5000\nend"


def _is_running(process_id):
    try:
        with open(f"/proc/{process_id}/stat", encoding="utf-8") as file:
            return file.read().rpartition(")")[2].split()[0] != "Z"
    except (FileNotFoundError, ProcessLookupError):
        return False


@pytest.mark.parametrize("commands", [
    "sleep 60 & echo $! > child; wait",
    # Neither of them listens to the first signal.
    "trap '' TERM; sleep 60 & echo $! > child; while :; do sleep 0.05; done",
])
def test_stopping_a_plugin_ends_what_it_started(folder, monkeypatch, commands):
    monkeypatch.setattr(plugin_dialog, "_STOP_TIME", 100)
    answers = []
    process = PluginProcess(_write(folder, "Slow.sh", commands), "Ana")
    process.done.connect(answers.append)
    process.start()
    child = folder / "child"
    _wait(lambda: child.exists() and child.read_text().strip())
    process_id = int(child.read_text())
    assert _is_running(process_id)

    process.stop()
    _wait(lambda: not plugin_dialog._running and not _is_running(process_id))
    assert not answers


def test_stopping_a_plugin_that_ended_does_nothing(folder, monkeypatch):
    """Its number is then 0, which would be the group of the tests."""
    groups = []
    monkeypatch.setattr(plugin_dialog.os, "killpg",
                        lambda *values: groups.append(values))
    process = PluginProcess(_write(folder, "Echo.sh", "echo x"), "Ana")
    process.stop()
    process._kill()
    assert not groups


# --- The dialog ---------------------------------------------------------

def _dialog(plugin, name="Ana"):
    dialog = PluginDialog(plugin, name)
    dialog.show()
    _wait(lambda: dialog._process is None)
    return dialog


def test_the_result_is_seen_before_it_is_accepted(folder):
    dialog = _dialog(_write(folder, "Echo.sh", "echo \"# $1\"; echo old >&2"))
    assert dialog.windowTitle() == "Echo"
    assert dialog.preview.viewer.toPlainText() == "Ana"
    assert dialog.messages_text.toPlainText() == "old"
    assert dialog.messages_panel.isVisible() and not dialog.progress_bar.isVisible()
    assert dialog.text is None
    dialog.accept_button.click()
    assert dialog.text == "# Ana\n" and dialog.result() == dialog.DialogCode.Accepted


@pytest.mark.parametrize("name, first_line, commands, status", [
    ("None.sh", "#!/bin/sh\n", "", "No results for “Ana”."),
    ("Fails.sh", "#!/bin/sh\n", "exit 4", "Fails failed (exit code 4)."),
    ("Dies.sh", "#!/bin/sh\n", "kill -KILL $$", "Dies ended unexpectedly (signal 9)."),
    ("Text.sh", "", "echo x", "Text could not be run. If it is a script, its first line "
     "must say what runs it, as in “#!/usr/bin/env python3”."),
    ("Windows.sh", "#!/bin/sh\r\n", "echo x",
     "Windows could not be run with “/bin/sh\\r”, as its first line says."),
])
def test_without_a_result_there_is_nothing_to_accept(
        folder, name, first_line, commands, status):
    dialog = _dialog(_write(folder, name, commands, first_line))
    assert dialog.status_label.text() == status
    assert not dialog.accept_button.isEnabled() and not dialog.preview.isVisible()
    # Nor with the Enter key, which tries again.
    QTest.keyClick(dialog.query_input, Qt.Key.Key_Return)
    assert dialog.isVisible() and dialog._process is not None
    _wait(lambda: dialog._process is None)


def test_a_plugin_removed_after_opening_the_list(folder):
    plugin = _write(folder, "Gone.sh")
    os.unlink(plugin.path)
    assert _dialog(plugin).status_label.text() == "Gone could not be run."


def test_the_name_can_be_changed(folder):
    dialog = _dialog(_write(folder, "Echo.sh", "echo \"$1\""))
    dialog.query_input.setText("Tanaka Ringo")
    QTest.keyClick(dialog.query_input, Qt.Key.Key_Return)
    assert dialog.isVisible() and not dialog.accept_button.isEnabled()
    _wait(lambda: dialog._process is None)
    # The key accepts what was found for the name that is written.
    QTest.keyClick(dialog.query_input, Qt.Key.Key_Return)
    assert dialog.text == "Tanaka Ringo\n" and not dialog.isVisible()


def test_only_the_last_search_counts(folder):
    dialog = PluginDialog(
        _write(folder, "Slow.sh", "[ \"$1\" = Ana ] && sleep 0.3; echo \"$1\""), "Ana")
    dialog.query_input.setText("Ringo")
    dialog._on_return_pressed()
    _wait(lambda: not plugin_dialog._running)
    QTest.qWait(350)
    assert dialog._found == "Ringo\n"


def test_the_plugin_can_be_stopped(folder):
    dialog = PluginDialog(_write(folder, "Slow.sh", "sleep 60"), "Ana")
    dialog.show()
    assert dialog.search_button.text() == "Stop" and dialog.progress_bar.isVisible()
    dialog.search_button.click()
    assert dialog.search_button.text() == "Search" and dialog.isVisible()
    assert dialog.status_label.text() == "Stopped."
    _wait(lambda: not plugin_dialog._running)


def test_closing_the_dialog_stops_the_plugin(folder):
    for close in (PluginDialog.reject, PluginDialog.close):
        dialog = PluginDialog(_write(folder, "Slow.sh", "sleep 60"), "Ana")
        dialog.show()
        close(dialog)
        _wait(lambda: not plugin_dialog._running)
        assert dialog.text is None


def test_the_window_below_may_be_deleted_meanwhile(folder):
    """Bagheera Manager makes the card again when the names change."""
    parent = QWidget()
    QTimer.singleShot(50, parent.deleteLater)
    plugin = _write(folder, "Slow.sh", "sleep 60")
    assert select_plugin_text(plugin, "Ana", parent) is None
    _wait(lambda: not plugin_dialog._running)


# --- The card -----------------------------------------------------------

def _entries(editor):
    """Open the list of the button; return its entries."""
    editor._list_sources()
    return [(action.text(), action.isEnabled())
            for action in editor.sources_menu.actions() if not action.isSeparator()]


def test_the_list_of_the_button(folder):
    editor = md_editor.MarkdownEditorWidget(template_text="", tag=HANAKO)
    assert _entries(editor) == [("Wikipedia", True)]
    assert not any(action.isSeparator() for action in editor.sources_menu.actions())

    _write(folder, "R&B.sh")
    denied = _write(folder, "Movies.sh", mode=0o644)
    assert _entries(editor) == [
        ("Wikipedia", True), ("Movies (without execution permission)", False),
        ("R&&B", True)]
    assert editor.sources_menu.actions()[1].isSeparator()
    assert editor.sources_menu.actions()[2].toolTip() == (
        f"To use it, run: chmod +x {shlex.quote(denied.path)}")


def test_the_arrow_opens_the_list_and_the_button_wikipedia(folder, monkeypatch, tmp_path):
    names = []
    monkeypatch.setattr(md_editor, "select_wikipedia_summary",
                        lambda name, parent=None: names.append(name))
    store = TagInformationStore(str(tmp_path / "info"))
    card = TagInformationEditor(HANAKO, store)
    card.show()
    button = card.toolbar.widgetForAction(card.editor.wikipedia_action)
    assert button.popupMode() == QToolButton.ToolButtonPopupMode.MenuButtonPopup
    button.click()
    assert names == ["Yamada Hanako"]

    opened = []

    def look():
        opened.append(QApplication.activePopupWidget())
        card.editor.sources_menu.close()

    QTimer.singleShot(50, look)
    QTest.mouseClick(button, Qt.MouseButton.LeftButton,
                     pos=button.rect().center() + (button.rect().topRight()
                                                   - button.rect().center()) * 0.9)
    _wait(lambda: opened)
    assert opened == [card.editor.sources_menu]
    # The entry of the list does the same as the button.
    card.editor.sources_menu.actions()[0].trigger()
    assert names == ["Yamada Hanako"] * 2
    card.close()
    store.env.close()


def test_the_card_gets_what_the_plugin_finds(folder, monkeypatch, tmp_path):
    _write(folder, "Echo.sh", "echo \"# $1\"")
    store = TagInformationStore(str(tmp_path / "info"))
    store.set_aliases(HANAKO, ["山田はなこ"], real_name=None)
    card = TagInformationEditor(HANAKO, store)
    questions = []

    def accept(dialog):
        _wait(lambda: dialog._process is None)
        dialog.accept_button.click()

    def append(box):
        questions.append((box.windowTitle(), box.text()))
        next(button for button in box.buttons() if button.text() == "Append").click()

    monkeypatch.setattr(PluginDialog, "exec", accept)
    monkeypatch.setattr(QMessageBox, "exec", append)
    assert _entries(card.editor)[1:] == [("Echo", True)]
    card.editor.sources_menu.actions()[-1].trigger()
    # An empty card asks nothing. The text is not saved yet.
    assert card.editor.get_markdown_text() == "# Yamada Hanako\n"
    assert not questions and not store.has_info(HANAKO)
    assert card.has_unsaved_changes()

    # The name chosen for the searches on the web is also the one given.
    card._set_search_name("山田はなこ")
    card.editor.sources_menu.actions()[-1].trigger()
    assert card.editor.get_markdown_text() == "# Yamada Hanako\n# 山田はなこ\n"
    assert questions == [("Echo", "The editor already contains text. What would you "
                          "like to do with the content of Echo?")]
    store.env.close()


def test_an_editor_deleted_during_the_search_is_left_alone(folder, monkeypatch):
    def select(_plugin, _name, parent):
        Shiboken.delete(parent)
        return "# Ana\n"

    monkeypatch.setattr(plugin_dialog, "select_plugin_text", select)
    editor = md_editor.MarkdownEditorWidget(template_text="", tag=HANAKO)
    editor._search_plugin(_write(folder, "Echo.sh"))
    assert not Shiboken.isValid(editor)


# --- The images that fail -----------------------------------------------

def test_the_card_tells_which_images_fail(monkeypatch, tmp_path):
    def fetch(url):
        raise md_editor.WikipediaError(f"HTTP 403 for {url}")

    monkeypatch.setattr(md_editor, "fetch_image", fetch)
    monkeypatch.setattr(md_editor, "_IMAGE_CACHE", {})
    store = TagInformationStore(str(tmp_path / "info"))
    address = f"https://example.com/{'a' * 300}.jpg"
    store.save_info(HANAKO, f"![x]({address})")
    card = TagInformationEditor(HANAKO, store)
    card.show()
    notice = card.editor.image_notice
    _wait(notice.isVisible)
    assert notice.text() == f"Could not load the image: HTTP 403 for {address}"
    # A long address does not widen the window.
    assert card.minimumSizeHint().width() < 400

    card.editor.set_markdown_text(
        "![x](https://example.com/a.jpg) ![y](https://example.com/b.jpg)")
    assert not notice.isVisible()
    _wait(notice.isVisible)
    assert notice.text() == (
        "Could not load 2 images. The last error is: "
        "HTTP 403 for https://example.com/b.jpg")
    card.editor.toggle_mode()
    assert not notice.isVisible()
    store.env.close()
