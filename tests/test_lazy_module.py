"""The viewer starts without the modules that few sessions need."""
import subprocess
import sys

from bagheeraview.core.utils import LazyModule


def test_the_module_is_imported_when_used():
    code = (
        "import sys\n"
        "from bagheeraview.core.utils import LazyModule\n"
        "module = LazyModule('colorsys')\n"
        "assert 'colorsys' not in sys.modules\n"
        "assert module.rgb_to_hsv(0, 0, 1)[2] == 1\n")
    subprocess.run([sys.executable, "-c", code], check=True)


def test_an_attribute_can_be_replaced(monkeypatch):
    module = LazyModule("colorsys")
    monkeypatch.setattr(module, "rgb_to_hsv", lambda *_args: "patched")
    assert module.rgb_to_hsv(0, 0, 1) == "patched"
    monkeypatch.undo()
    assert module.rgb_to_hsv(0, 0, 1)[2] == 1


def test_the_viewer_starts_without_numpy():
    code = (
        "import sys\n"
        "import bagheeraview.core.app\n"
        "assert not {'numpy', 'imagehash'} & set(sys.modules)\n")
    subprocess.run([sys.executable, "-c", code], check=True)
