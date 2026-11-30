import gc
import os
import sys

# Run Qt without a real display. Tests that open windows on a live Wayland
# session can break the compositor connection ("toplevel id is already
# used"), which makes Qt abort the whole run. Set QT_QPA_PLATFORM explicitly
# to test against a real platform. It must be set before Qt is imported.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

sys.path.insert(
    0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../src')))

# One QApplication for the whole session. Many fixtures use
# "QApplication.instance() or QApplication([])"; when the first of them ran
# with no application yet, the instance was only referenced by that fixture
# and was destroyed after the test, while widgets and pending events from it
# were still alive. The next test processing events then crashed
# (segmentation fault). Keeping a module-level reference avoids that.
_QAPP = QApplication.instance() or QApplication([])

# Run the garbage collector only on the main thread. Tests leave Qt objects
# (whole main windows) in reference cycles; when an automatic collection
# was triggered by an allocation in a worker thread (e.g. the image
# scanner), Python destroyed those widgets outside the GUI thread and Qt
# crashed with a segmentation fault at a random later test.
gc.disable()


@pytest.fixture(autouse=True)
def _collect_garbage_on_main_thread():
    yield
    gc.collect()
