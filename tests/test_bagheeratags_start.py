"""What Bagheera Tags loads to show its window.

It is opened for a few files many times a day: a module that only a dialog
uses is imported by that dialog. See the note at the top of
bagheeraview/core/widgets.py.
"""
import os
import subprocess
import sys

# Together they took 115 ms of a start of 640 ms. (PySide6 loads tempfile,
# pathlib and inspect.)
SLOW_MODULES = (
    "bagheerainfo.gui.card", "bagheerainfo.gui.md_editor",
    "bagheerainfo.gui.querycompleter", "bagheerainfo.gui.wikipedia_summary",
    "bagheerasearch.core.search_lib", "bagheeraview.core.imagescanner",
    "bagheeraview.core.metadatamanager", "bagheeraview.core.xmpmanager",
    "exiv2", "hashlib", "html", "http.client", "numpy", "psutil", "ssl",
    "subprocess", "urllib.parse", "urllib.request")

START = """
import sys
from PySide6.QtWidgets import QApplication

def show():
    app = QApplication.instance()
    app.processEvents()
    window = app.activeWindow() or app.topLevelWidgets()[0]
    assert window.tag_widget.item_mapping, "The tags are not shown"
    loaded = [name for name in {modules} if name in sys.modules]
    assert not loaded, loaded
    {then}
    return 0

QApplication.exec = staticmethod(show)
from bagheeratags.gui.main import main
sys.argv = ["bagheeratags", {path!r}]
main()
"""


def _start(tmp_path, then="pass"):
    path = tmp_path / "a.jpg"
    path.touch()
    os.setxattr(path, "user.xdg.tags", b"Person/Ana")
    code = START.format(modules=SLOW_MODULES, path=str(path), then=then)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen",
               BAGHEERA_CONFIG_DIR=str(tmp_path / "config"),
               BAGHEERA_DATA_DIR=str(tmp_path / "data"),
               PYTHONPATH=":".join(path for path in sys.path if path))
    result = subprocess.run([sys.executable, "-c", code], env=env,
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    return result


def test_the_window_is_shown_without_the_slow_modules(tmp_path):
    _start(tmp_path)


def test_the_tag_information_can_be_opened_after_that(tmp_path):
    """The editor is imported when it is opened."""
    result = _start(tmp_path, then=(
        "window.tag_widget.on_tag_info_requested('Person/Ana'); "
        "print(type(window.tag_widget.markdown_editor).__name__)"))
    assert result.stdout.split() == ["MarkdownEditorWidget"]
