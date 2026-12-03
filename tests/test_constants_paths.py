"""The configuration path follows the XDG defaults when the variables are unset."""
import os
import subprocess
import sys

SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))


def _constant(env, name):
    """Import the constants in a clean interpreter and return one of them."""
    code = ("import bagheeraview.core.constants as c; "
            f"print(c.{name})")
    result = subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True,
        text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip().splitlines()[-1]


def _config_dir(env):
    return _constant(env, "CONFIG_DIR")


def _base_env(home):
    env = {key: value for key, value in os.environ.items()
           if key not in ("XDG_CONFIG_HOME", "XDG_DATA_HOME",
                          "BAGHEERA_CONFIG_DIR", "BAGHEERA_DATA_DIR")}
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


def test_data_dir_defaults_to_dot_local_share(tmp_path):
    assert _constant(_base_env(tmp_path), "APP_DATA_DIR") == os.path.join(
        str(tmp_path), ".local", "share", "iserantes", "bagheeraview")


def test_dir_variables_move_config_and_data_but_not_models(tmp_path):
    env = _base_env(tmp_path)
    env["BAGHEERA_CONFIG_DIR"] = str(tmp_path / "profile" / "config")
    env["BAGHEERA_DATA_DIR"] = str(tmp_path / "profile" / "data")
    assert _constant(env, "CONFIG_PATH") == str(
        tmp_path / "profile" / "config" / "bagheeraviewrc")
    assert _constant(env, "CACHE_PATH") == str(
        tmp_path / "profile" / "data" / "thumbnails")
    # The downloaded models are shared with the default data folder.
    assert _constant(env, "MEDIAPIPE_FACE_MODEL_PATH") == os.path.join(
        str(tmp_path), ".local", "share", "iserantes", "bagheeraview",
        "blaze_face_short_range.tflite")
