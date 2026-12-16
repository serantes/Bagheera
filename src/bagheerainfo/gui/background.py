"""Calls that may take long, such as network requests, off the GUI thread."""
import logging
import threading

from PySide6.QtCore import QObject, Signal, Slot

logger = logging.getLogger(__name__)

# The calls still running: whoever started one may be gone before it ends.
_running = set()


class BackgroundCall(QObject):
    """Run a function in a thread that the application does not wait for.

    Leaving the application destroys the running QThreads, which aborts it,
    and a request may take half a minute to fail. A daemon thread is simply
    left behind.

    Signals:
        done(object, object, object): The token of the call, the result of
            the function (None if it failed) and the exception it raised
            (None if it did not). Emitted in the thread of this object.
    """

    done = Signal(object, object, object)
    _returned = Signal(object, object)

    def __init__(self, function, token=None):
        """Prepare the call.

        Args:
            function (Callable[[], object]): What is run.
            token (object): Given back with the result, to tell an answer
                that is no longer wanted.
        """
        super().__init__()
        self._function = function
        self._token = token
        self._returned.connect(self._deliver)

    def start(self):
        """Run the function."""
        _running.add(self)
        threading.Thread(
            target=self._run, name=type(self).__name__, daemon=True).start()

    def _run(self):
        try:
            result, error = self._function(), None
        except Exception as exception:  # noqa: BLE001 - given to the caller
            logger.debug("Background call failed", exc_info=True)
            result, error = None, exception
        try:
            self._returned.emit(result, error)
        except RuntimeError:
            pass  # The application is gone.

    @Slot(object, object)
    def _deliver(self, result, error):
        _running.discard(self)
        self.done.emit(self._token, result, error)
        self.deleteLater()
