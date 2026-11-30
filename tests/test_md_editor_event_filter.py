from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from bagheeraview.core import md_editor


def _shortcut_override_accepted(widget):
    event = QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_F5,
                      Qt.KeyboardModifier.NoModifier)
    event.ignore()
    QApplication.sendEvent(widget, event)
    return event.isAccepted()


def test_editor_watches_application_events_only_while_shown(qapp):
    """The application-wide filter is only active while the editor shows.

    A filter left on the whole application by an editor that is not shown
    received the events of every other object, and crashed PySide when it
    wrapped QtQuick objects of other widgets.
    """
    editor = md_editor.MarkdownEditorWidget(
        template_text="", capture_keys=True, confirm_close=False)
    try:
        assert not _shortcut_override_accepted(editor)

        editor.show()
        assert _shortcut_override_accepted(editor)

        editor.hide()
        assert not _shortcut_override_accepted(editor)
    finally:
        editor.close()
        editor.deleteLater()
        qapp.processEvents()
