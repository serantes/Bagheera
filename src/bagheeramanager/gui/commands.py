"""
Undo and redo in Bagheera Manager.

Every action on the entities (aliases, joins, kinds, links, credits) only
writes the entity and credit records of the store: a command keeps their
snapshots before and after, and undoing puts the first back. Saving a card
or renaming a tag also changes other records, so the window clears the
history then.

Classes:
    SnapshotCommand: An action on the entities, undone with snapshots.
"""
from PySide6.QtGui import QUndoCommand


class SnapshotCommand(QUndoCommand):
    """An action already done on the entities, undone with snapshots."""

    def __init__(self, store, before, after, text, on_change):
        """Create the command.

        Args:
            store (TagInformationStore): The store.
            before (object): Snapshot before the action (snapshot_entities).
            after (object): Snapshot after it.
            text (str): Name of the action, for the Edit menu.
            on_change (Callable[[], None]): Called after undo and redo.
        """
        super().__init__(text)
        self.store = store
        self.before = before
        self.after = after
        self.on_change = on_change
        self._done = True

    def redo(self):
        """Do the action again (the first time it is already done)."""
        if self._done:
            self._done = False
            return
        self.store.restore_entities(self.after)
        self.on_change()

    def undo(self):
        """Put back the records as they were before the action."""
        self.store.restore_entities(self.before)
        self.on_change()
