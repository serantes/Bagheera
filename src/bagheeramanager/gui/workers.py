"""
Background work of Bagheera Manager.

Reading the Baloo index, searching files and asking Wikidata take from a
moment to several seconds: they run in these threads and give their result
back through signals. None of them touches a widget.

Classes:
    HarvestWorker: Read the names of the Baloo index.
    FileSearchWorker: Search the files of a query.
    CallWorker: Run a function (network requests).
"""
import logging

from PySide6.QtCore import QThread, Signal, Slot

from bagheerainfo.gui.background import BackgroundCall

logger = logging.getLogger(__name__)


class HarvestWorker(QThread):
    """Read the person values, albums and tags of the Baloo index.

    The harvest is saved to its file in this thread too.

    Signals:
        harvested(object): The Harvest read; None when the index has not
            changed since the known harvest.
        failed(str): The reading failed.
    """

    harvested = Signal(object)
    failed = Signal(str)

    def __init__(self, harvest_file, known_mtime=None, parent=None):
        """Prepare the reading.

        Args:
            harvest_file (str): Where the harvest is saved.
            known_mtime (float | None): Index time of the harvest already
                read; the index is not read again if it has not changed.
            parent (QObject | None): The parent object.
        """
        super().__init__(parent)
        self.harvest_file = harvest_file
        self.known_mtime = known_mtime

    def run(self):
        """Read the index; stop when an interruption is requested."""
        try:
            from bagheerasearch.tools.harvest_tools import (
                HarvestCancelled, baloo_index_mtime, harvest_baloo)
        except ImportError as error:
            logger.exception("Bagheera Search cannot read the Baloo index")
            self.failed.emit(str(error))
            return
        try:
            if self.known_mtime is not None and \
                    baloo_index_mtime() == self.known_mtime:
                self.harvested.emit(None)
                return
            harvest = harvest_baloo(should_stop=self.isInterruptionRequested)
            try:
                harvest.save(self.harvest_file)
            except OSError:
                logger.warning("Could not save the names harvest to %s",
                               self.harvest_file, exc_info=True)
            self.harvested.emit(harvest)
        except HarvestCancelled:
            return
        except Exception as error:  # noqa: BLE001 - reported to the user
            logger.exception("Could not read the names of the Baloo index")
            self.failed.emit(str(error))

    def stop(self):
        """Ask the reading to stop and wait for it."""
        self.requestInterruption()
        self.wait()


class FileSearchWorker(QThread):
    """Search the files of a Baloo query with Bagheera Search.

    Signals:
        found(int, list, bool): The request number, the paths found and
            whether there were more than the limit.
        failed(int, str): The request number and the error.
    """

    found = Signal(int, list, bool)
    failed = Signal(int, str)

    def __init__(self, request, query, folder, limit, alias_index,
                 parent=None, entity_index=None, entity_catalog=None):
        """Prepare the search.

        Args:
            request (int): Number of the request, given back with the result.
            query (str): The Baloo query.
            folder (str | None): Folder the search is limited to.
            limit (int): Most paths returned.
            alias_index (AliasIndex | None): The tag aliases.
            parent (QObject | None): The parent object.
            entity_index (EntityIndex | None): The entities, whose names
                are looked for as Bagheera Search GUI does.
            entity_catalog (Catalog | None): The names harvest joined with
                them.
        """
        super().__init__(parent)
        self.request = request
        self.query = query
        self.folder = folder
        self.limit = limit
        self.alias_index = alias_index
        self.entity_index = entity_index
        self.entity_catalog = entity_catalog
        self._cancelled = False

    def cancel(self):
        """Stop at the next file; the result is not given."""
        self._cancelled = True

    def run(self):
        """Run the query and give the paths found."""
        try:
            from bagheerasearch.core.search_lib.search import BagheeraSearcher
            # As Bagheera Search GUI searches, so that it finds the same
            # files when the query is opened there.
            searcher = BagheeraSearcher(
                alias_index=self.alias_index, entity_index=self.entity_index,
                entity_catalog=self.entity_catalog)
            main_options = {"directory": self.folder} if self.folder else {}
            options = {"limit": self.limit + 1, "offset": 0}
            paths = []
            for item in searcher.search(self.query, main_options, options):
                if self._cancelled:
                    return
                paths.append(item["path"])
            if not self._cancelled:
                more = len(paths) > self.limit
                self.found.emit(self.request, paths[:self.limit], more)
        except Exception as error:  # noqa: BLE001 - reported to the user
            logger.warning("Search failed: %s", self.query, exc_info=True)
            if not self._cancelled:
                self.failed.emit(self.request, str(error))


class CallWorker(BackgroundCall):
    """Run a function in the background; leaving does not wait for it.

    Signals:
        succeeded(object): Its result.
        failed(str): The error it raised.
    """

    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, function):
        """Prepare the call.

        Args:
            function (Callable[[], object]): What is run.
        """
        super().__init__(function)
        self.done.connect(self._on_done)

    @Slot(object, object, object)
    def _on_done(self, _token, result, error):
        if error is None:
            self.succeeded.emit(result)
        else:
            logger.warning("Background call failed: %r", error)
            self.failed.emit(str(error))
