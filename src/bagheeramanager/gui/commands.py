"""
Undo and redo in Bagheera Manager.

Every action on the entities (aliases, joins, kinds, links, credits) only
writes their records, the credits and the aliases of the linked tags in the
store: a command keeps those it changed, before and after, and undoing puts
the first back. The rest are not touched, as another window may have changed
them. Saving a card or renaming a tag also changes other records, so the
window clears the history then.

Classes:
    EntitiesCommand: An action on the entities, undone with its records.
"""
from PySide6.QtGui import QUndoCommand

from bagheerainfo.core.store import EntitiesChangedError


class EntitiesCommand(QUndoCommand):
    """An action already done on the entities, undone with its records."""

    def __init__(self, store, changes, text, on_change, on_conflict):
        """Create the command.

        Args:
            store (TagInformationStore): The store.
            changes (dict): The records changed (see store.entity_changes).
            text (str): Name of the action, for the Edit menu.
            on_change (Callable[[], None]): Called after undo and redo.
            on_conflict (Callable[[str], None]): Called before, with the
                name of the action, when it can no longer be undone or
                redone; it leaves the history.
        """
        super().__init__(text)
        self.store = store
        self.changes = changes
        self.on_change = on_change
        self.on_conflict = on_conflict
        self._done = True

    def redo(self):
        """Do the action again (the first time it is already done)."""
        if self._done:
            self._done = False
            return
        self._put(undo=False)

    def undo(self):
        """Put back the records as they were before the action."""
        self._put(undo=True)

    def _put(self, undo):
        try:
            self.store.put_entity_changes(self.changes, undo)
        except EntitiesChangedError:
            self.setObsolete(True)
            self.on_conflict(self.text())
        self.on_change()
