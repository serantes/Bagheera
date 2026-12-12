"""Read-only window for the complete Bagheera Search help."""

import sys

from PySide6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QPlainTextEdit, QVBoxLayout,
)

from bagheerasearch.core.help_texts import query_syntax_help
from bagheerasearch.core.i18n import i18nc


class HelpDialog(QDialog):
    """Window with the query syntax of Bagheera Search."""

    def __init__(self):
        """Create the window with the help in the current language."""
        super().__init__()
        self.setWindowTitle(i18nc("@title", "Search help"))
        self.resize(900, 650)

        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setPlainText(query_syntax_help("Bagheera Search", "bagheerasearch"))

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.text)
        layout.addWidget(buttons)


def main():
    """Show the help until its window is closed."""
    app = QApplication(sys.argv)
    app.setApplicationName("Bagheera Search")
    dialog = HelpDialog()
    dialog.exec()


if __name__ == "__main__":
    main()
