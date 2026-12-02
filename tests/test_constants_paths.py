"""The configuration path follows the XDG defaults when the variables are unset."""
import os
import subprocess
import sys

SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))


def _config_dir(env):
    """Import the constants in a clean interpreter and return CONFIG_DIR."""
    code = ("import bagheeraview.core.constants as c; "
            "print(c.CONFIG_DIR)")
    result = subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True,
        text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip().splitlines()[-1]


def _base_env(home):
    env = {key: value for key, value in os.environ.items()
           if key != "XDG_CONFIG_HOME"}
    env.update(HOME=str(home), PYTHONPATH=SRC, QT_QPA_PLATFORM="offscreen",
               BAGHEERA_LANG="en")
    return env


def test_config_dir_defaults_to_dot_config_without_xdg_config_home(tmp_path):
    # Many sessions do not export XDG_CONFIG_HOME; the import used to fail
    # with "TypeError: expected str, bytes or os.PathLike object".
    assert _config_dir(_base_env(tmp_path)) == os.path.join(
        str(tmp_path), ".config", "iserantes", "bagheeraview")


def test_config_dir_follows_xdg_config_home(tmp_path):
    env = _base_env(tmp_path)
    env["XDG_CONFIG_HOME"] = str(tmp_path / "cfg")
    assert _config_dir(env) == os.path.join(
        str(tmp_path / "cfg"), "iserantes", "bagheeraview")
