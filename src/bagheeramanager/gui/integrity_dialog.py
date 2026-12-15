"""
The problems of the names, with what can be done to each one.

The problems come from bagheerainfo.core.integrity. The dialog does not
change anything itself: it tells the window which fix was chosen, so that
fixing a problem is an action like the others, with undo.

Classes:
    IntegrityDialog: The list of problems.

Functions:
    problem_title: What a kind of problem is.
    problem_explanation: Why it is a problem and how it is solved.
    problem_text: The line of a problem.
    fix_text: What a fix does.
"""
from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QDialog, QDialogButtonBox, QLabel, QMenu,
    QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from bagheerainfo.core.integrity import ERROR, PROBLEM_SEVERITIES, WARNING

from .i18n import i18nc

_ICONS = {ERROR: "dialog-error", WARNING: "dialog-warning"}

#: Fixes that can be done to several problems at once: they ask nothing.
BATCH_ACTIONS = frozenset((
    "remove_name", "unlink_tag", "forget_card", "clear_kind",
    "delete_entity", "set_credit", "move_credit", "delete_credit"))


def problem_title(code):
    """Return what a kind of problem is (see integrity.PROBLEM_SEVERITIES)."""
    titles = {
        "unreadable_record": i18nc("@item problem", "Damaged records"),
        "same_wikidata": i18nc("@item problem", "Identified as the same Wikidata item"),
        "shared_tag": i18nc("@item problem", "Tag linked to several names"),
        "shared_name": i18nc("@item problem", "Same name in several entities"),
        "shared_album": i18nc("@item problem", "Albums that cannot be told apart"),
        "lost_album": i18nc("@item problem", "Albums without artist, folder or files"),
        "split_key": i18nc("@item problem", "Splits that are not applied"),
        "split_name": i18nc("@item problem", "Names that are split or ignored"),
        "split_chain": i18nc("@item problem", "Splits into names that are split too"),
        "split_same_entity": i18nc("@item problem", "Splits that name someone twice"),
        "split_unrelated": i18nc("@item problem", "Splits into unrelated names"),
        "similar_name": i18nc("@item problem", "Names with one different letter"),
        "short_imported_name": i18nc("@item problem", "Doubtful names from Wikidata"),
        "different_cards": i18nc("@item problem", "Linked tags with another card"),
        "missing_card": i18nc("@item problem", "Missing cards"),
        "missing_tag": i18nc("@item problem", "Links to missing tags"),
        "alias_without_tag": i18nc("@item problem", "Aliases of missing tags"),
        "unused_card": i18nc("@item problem", "Cards of nobody"),
        "unused_split": i18nc("@item problem", "Splits of missing values"),
    }
    return titles[code]


def problem_explanation(code):
    """Return why a kind of problem is one, and how it is solved."""
    texts = {
        "unreadable_record": i18nc(
            "@info", "The record cannot be read, so it is ignored: what it had is lost."),
        "same_wikidata": i18nc(
            "@info", "They are the same one, or one of them was identified wrongly: "
            "join them, or identify the wrong one again."),
        "shared_tag": i18nc(
            "@info", "The files of the tag are counted for all of them. Join them if they "
            "are the same one, or unlink the tag from the others."),
        "shared_name": i18nc(
            "@info", "The files with this name are counted for all of them. Join them if "
            "they are the same one, or remove the name from the others."),
        "shared_album": i18nc(
            "@info", "They have the same title and the same artist or folder: only the "
            "first one gets the files."),
        "lost_album": i18nc(
            "@info", "Wikidata probably turned a person or group into an album, so it is not "
            "in the lists of people."),
        "split_key": i18nc(
            "@info", "The split is stored under another value, so it does nothing."),
        "split_name": i18nc(
            "@info", "The value with this name credits other names, or nobody, so this name "
            "finds no files. Remove it, or change the split."),
        "split_chain": i18nc(
            "@info", "One of the names given has its own split, which is not applied here."),
        "split_same_entity": i18nc(
            "@info", "Two of the names are the same entity. It is only wrong when they are "
            "different people and one has an alias that is not theirs."),
        "split_unrelated": i18nc(
            "@info", "The name has no word in common with the value: it may be a mistake."),
        "similar_name": i18nc(
            "@info", "One of them, written in a split, may be misspelled. Join them if they "
            "are the same one."),
        "short_imported_name": i18nc(
            "@info", "Files with this one-word name are credited because of Wikidata: they "
            "may be somebody else's."),
        "different_cards": i18nc(
            "@info", "A tag and the name it is linked to should share their card."),
        "missing_card": i18nc("@info", "The card no longer exists."),
        "missing_tag": i18nc(
            "@info", "No file has the tag: it may have been renamed or deleted by "
            "another application."),
        "alias_without_tag": i18nc(
            "@info", "No file has the tag, so its aliases do nothing. They are used again if "
            "the tag comes back."),
        "unused_card": i18nc("@info", "No name nor tag uses the card, so it is not shown."),
        "unused_split": i18nc(
            "@info", "No file has the value now. The split is used again if it comes back."),
    }
    return texts[code]


def problem_text(problem, entity_name):
    """Return the line of a problem.

    Args:
        problem (integrity.Problem): The problem.
        entity_name (Callable[[str], str]): The name of an entity, by its
            identifier.

    Returns:
        str: The entities, values and names it is about.
    """
    entities = ", ".join(entity_name(entity_id)
                         for entity_id in problem.entity_ids)
    names = "; ".join(name for name in problem.names if name)
    if problem.code == "similar_name":
        return names.replace("; ", " / ")
    if problem.code == "split_name":
        names = names or i18nc("@item a value that credits nobody", "nobody")
    parts = [part for part in (entities, problem.subject) if part]
    # The name of a leftover is the value that was split.
    text = " · ".join(dict.fromkeys(parts))
    if not names:
        return text
    if problem.code.startswith("split") or problem.code == "unused_split":
        return f"{text} → {names}"
    return f"{text}: {names}"


def fix_text(fix, entity_name):
    """Return what a fix does, for its menu entry."""
    name = entity_name(fix.entity_id) if fix.entity_id else ""
    match fix.action:
        case "join":
            return i18nc("@action:inmenu", "Join as the Same Entity…")
        case "remove_name":
            return i18nc("@action:inmenu %1 is an alias, %2 whose it is",
                         "Remove '%1' from '%2'", fix.text, name)
        case "unlink_tag":
            return i18nc("@action:inmenu %1 is a tag, %2 a person",
                         "Unlink '%1' from '%2'", fix.text, name)
        case "share_card":
            return i18nc("@action:inmenu", "Share the Card with the Tag…")
        case "forget_card":
            return i18nc("@action:inmenu", "Forget the Missing Card")
        case "clear_kind":
            return i18nc("@action:inmenu", "It Is Not an Album")
        case "delete_entity":
            return i18nc("@action:inmenu", "Delete '%1'", name)
        case "set_credit":
            return i18nc("@action:inmenu %1 is a list of names",
                         "Split into: %1", "; ".join(fix.names))
        case "move_credit":
            return i18nc("@action:inmenu", "Apply the Split")
        case "delete_credit":
            return i18nc("@action:inmenu", "Go Back to the Automatic Split")
    raise ValueError(f"Unknown fix {fix.action!r}")


class IntegrityDialog(QDialog):
    """The problems of the names, grouped by what they are.

    Signals:
        show_requested(str): Show an entity (its identifier).
        fixes_requested(object): Do some fixes: a list of (Problem, Fix).
        dismiss_requested(object, bool): Dismiss (True) some problems, a
            list, or tell them again (False).
    """

    show_requested = Signal(str)
    fixes_requested = Signal(object)
    dismiss_requested = Signal(object, bool)

    def __init__(self, parent=None):
        """Build the dialog, without problems."""
        super().__init__(parent)
        self.setWindowTitle(i18nc("@title:window", "Check Names"))
        self.resize(760, 520)
        self._problems = []
        self._dismissed = frozenset()
        self._entity_name = str
        layout = QVBoxLayout(self)
        self.summary_label = QLabel()
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        layout.addWidget(self.tree, 1)
        self.explanation_label = QLabel()
        self.explanation_label.setWordWrap(True)
        self.explanation_label.setTextFormat(Qt.PlainText)
        layout.addWidget(self.explanation_label)
        self.dismissed_check = QCheckBox(i18nc(
            "@option:check", "Show the dismissed ones"))
        layout.addWidget(self.dismissed_check)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        self.show_button = QPushButton(i18nc("@action:button", "Show"))
        self.show_button.setToolTip(i18nc(
            "@info:tooltip", "Show the name in the window"))
        self.fix_button = QPushButton(QIcon.fromTheme("tools-wizard"), i18nc(
            "@action:button", "Fix"))
        self.fix_menu = QMenu(self)
        self.fix_button.setMenu(self.fix_menu)
        self.dismiss_button = QPushButton()
        for button in (self.show_button, self.fix_button, self.dismiss_button):
            button.setAutoDefault(False)
            buttons.addButton(button, QDialogButtonBox.ActionRole)
        layout.addWidget(buttons)
        buttons.rejected.connect(self.close)
        self.dismissed_check.toggled.connect(self._populate)
        self.tree.itemSelectionChanged.connect(self._update_actions)
        self.tree.itemDoubleClicked.connect(self._show_current)
        self.tree.customContextMenuRequested.connect(self._show_menu)
        self.show_button.clicked.connect(self._show_current)
        self.dismiss_button.clicked.connect(self._dismiss)
        self._populate()

    def set_problems(self, problems, dismissed, entity_name):
        """Show some problems, keeping the place in the list.

        Args:
            problems (Sequence[integrity.Problem]): The problems.
            dismissed (Collection[str]): Keys of the dismissed ones.
            entity_name (Callable[[str], str]): The name of an entity, by
                its identifier.
        """
        order = {code: position
                 for position, code in enumerate(PROBLEM_SEVERITIES)}
        self._problems = sorted(problems, key=lambda problem: (
            order[problem.code], problem_text(problem, entity_name).casefold()))
        self._dismissed = frozenset(dismissed)
        self._entity_name = entity_name
        self._populate()

    @Slot()
    def _populate(self, *_args):
        selected = {problem.key for problem in self.selected()}
        position = self.tree.verticalScrollBar().value()
        self.tree.blockSignals(True)
        self.tree.clear()
        groups = {}
        hidden = 0
        for problem in self._problems:
            dismissed = problem.key in self._dismissed
            if dismissed and not self.dismissed_check.isChecked():
                hidden += 1
                continue
            group = groups.get(problem.code)
            if group is None:
                group = groups[problem.code] = QTreeWidgetItem(self.tree)
                group.setIcon(0, QIcon.fromTheme(_ICONS.get(
                    problem.severity, "dialog-information")))
                group.setFlags(Qt.ItemIsEnabled)
            item = QTreeWidgetItem(
                group, [problem_text(problem, self._entity_name)])
            item.setToolTip(0, item.text(0))
            item.setData(0, Qt.UserRole, problem)
            if dismissed:
                font = item.font(0)
                font.setItalic(True)
                item.setFont(0, font)
            item.setSelected(problem.key in selected)
        for code, group in groups.items():
            group.setText(0, f"{problem_title(code)} ({group.childCount()})")
            group.setExpanded(True)
        self.tree.blockSignals(False)
        self.tree.verticalScrollBar().setValue(position)
        self.summary_label.setText(
            i18nc("@info", "No problems were found in the names.") if not self._problems
            else i18nc("@info", "There are no problems left, except the dismissed ones.")
            if not groups else i18nc(
                "@info", "These names contradict each other or may be wrong. Nothing is "
                "changed until you choose how to fix it."))
        self.dismissed_check.setEnabled(
            bool(hidden) or self.dismissed_check.isChecked())
        self._update_actions()

    def selected(self):
        """Return the selected problems, in the order of the list."""
        keys = {item.data(0, Qt.UserRole).key
                for item in self.tree.selectedItems()
                if item.data(0, Qt.UserRole) is not None}
        return [problem for problem in self._problems if problem.key in keys]

    def _choices(self, problems):
        """Return the fixes of some problems: (text, [(problem, fix)...])."""
        if len(problems) == 1:
            return [(fix_text(fix, self._entity_name), [(problems[0], fix)])
                    for fix in problems[0].fixes]
        # Several ones: the only fix of each, when it is the same.
        if not problems or any(len(problem.fixes) != 1 for problem in problems):
            return []
        fixes = [problem.fixes[0] for problem in problems]
        if len({fix.action for fix in fixes}) != 1 or \
                fixes[0].action not in BATCH_ACTIONS:
            return []
        return [(i18nc("@action:inmenu %1 is a number of problems",
                       "Fix the %1 Selected", len(problems)),
                 list(zip(problems, fixes)))]

    @Slot()
    def _update_actions(self):
        problems = self.selected()
        self.fix_menu.clear()
        for text, chosen in self._choices(problems):
            # An ampersand of a name is not a shortcut.
            self.fix_menu.addAction(
                text.replace("&", "&&"),
                lambda chosen=chosen: self.fixes_requested.emit(chosen))
        self.fix_button.setEnabled(not self.fix_menu.isEmpty())
        self.show_button.setEnabled(
            len(problems) == 1 and bool(problems[0].entity_ids))
        self.dismiss_button.setEnabled(bool(problems))
        self.dismiss_button.setText(
            i18nc("@action:button", "Tell Again") if self._all_dismissed(problems)
            else i18nc("@action:button", "Dismiss"))
        codes = {problem.code for problem in problems}
        self.explanation_label.setText(
            problem_explanation(codes.pop()) if len(codes) == 1 else "")

    def _all_dismissed(self, problems):
        return bool(problems) and all(
            problem.key in self._dismissed for problem in problems)

    @Slot()
    def _show_current(self, *_args):
        problems = self.selected()
        if len(problems) == 1 and problems[0].entity_ids:
            self.show_requested.emit(problems[0].entity_ids[0])

    @Slot()
    def _dismiss(self):
        problems = self.selected()
        if problems:
            self.dismiss_requested.emit(problems,
                                        not self._all_dismissed(problems))

    @Slot(object)
    def _show_menu(self, position):
        if self.selected() and not self.fix_menu.isEmpty():
            self.fix_menu.exec(self.tree.viewport().mapToGlobal(position))
