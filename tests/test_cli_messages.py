"""Command line messages of Bagheera Image Viewer and their translations."""
import os
import subprocess
import sys

import pytest

from bagheeraview import cli, paths
from bagheeraview.core import app

SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))


def _exit_message(capsys, function, *args):
    with pytest.raises(SystemExit) as exit_info:
        function(*args)
    assert exit_info.value.code == 2
    return capsys.readouterr().err.strip()


def test_resolution_without_value_reports_error(capsys):
    # It used to fail with IndexError while printing the value.
    assert _exit_message(capsys, app._extract_resolution, ["--resolution"]) \
        == "Error: --resolution requires a value (e.g. --resolution 1920x1080)"


def test_resolution_is_reported_after_validation(capsys):
    assert app._extract_resolution(["--resolution", "800X600", "a"]) == (
        ["a"], (800, 600))
    assert capsys.readouterr().out.strip() == "Setting resolution to 800x600"
    assert _exit_message(capsys, app._extract_resolution,
                         ["--resolution", "0x5"]) \
        == "Error: invalid --resolution: dimensions must be positive, got 0x5"


@pytest.mark.parametrize(("language", "expected"), [
    ("es", "Error: --resolution no válido: "
           "las dimensiones deben ser números enteros, se recibió 'axb'"),
    ("gl", "Erro: --resolution non válido: "
           "as dimensións deben ser números enteiros, recibiuse 'axb'"),
])
def test_resolution_messages_are_translated(ui_language, capsys, language,
                                            expected):
    ui_language(language)
    assert _exit_message(capsys, app._extract_resolution,
                         ["--resolution", "axb"]) == expected


def test_library_messages_are_translated(ui_language, capsys, monkeypatch):
    ui_language("es")
    monkeypatch.setitem(app.APP_CONFIG, "library_scopes", {})
    assert _exit_message(capsys, app._apply_library_option, "nada") == (
        'Error: ámbito de la biblioteca desconocido "nada". '
        "Ámbitos disponibles: ninguno")
    assert _exit_message(capsys, app._extract_library, ["--library"]) == (
        "Error: --library necesita el nombre de un ámbito de la biblioteca")


def test_folder_option_messages_are_translated(ui_language, capsys,
                                               monkeypatch):
    ui_language("gl")
    with pytest.raises(ValueError, match="^--data-dir precisa un cartafol$"):
        paths.extract_dir_options(["--data-dir"])
    monkeypatch.setattr(sys, "argv", ["bagheeraview", "--config-dir="])
    assert _exit_message(capsys, cli.main) == \
        "Erro: --config-dir precisa un cartafol"


def test_cli_error_follows_bagheera_lang_without_loading_qt(compiled_catalogs):
    # The options are read before the configuration and Qt are loaded.
    code = ("import sys; from bagheeraview.core import i18n; "
            f"i18n._locale_dirs = lambda: [{str(compiled_catalogs)!r}]; "
            "from bagheeraview import cli; sys.argv = ['x', '--data-dir'];\n"
            "try:\n    cli.main()\n"
            "except SystemExit:\n"
            "    print('PySide6' in sys.modules)")
    env = dict(os.environ, PYTHONPATH=SRC, BAGHEERA_LANG="es")
    result = subprocess.run([sys.executable, "-c", code], env=env,
                            capture_output=True, text=True, timeout=60)
    assert result.stderr.strip() == "Error: --data-dir necesita una carpeta"
    assert result.stdout.strip() == "False"
