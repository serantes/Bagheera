"""What Bagheera Search loads, and the short ways for ASCII names."""
import random
import subprocess
import sys
import unicodedata

from bagheerainfo.core import aliases
from bagheerasearch.tools.baloo_tools.baloo_tools import normalize_text


def test_pyparsing_is_imported_only_for_having():
    code = (
        "import sys\n"
        "import bagheerasearch.core.search_lib\n"
        "search = sys.modules['bagheerasearch.core.search_lib.search']\n"
        "assert search._having_filter(None) == (None, {})\n"
        "assert 'pyparsing' not in sys.modules\n"
        "assert search._having_filter('width>3')[0]({'width': 4})\n"
        "assert 'pyparsing' in sys.modules\n")
    subprocess.run([sys.executable, "-c", code], check=True, env={
        "PYTHONPATH": ":".join(path for path in sys.path if path)})


def _long_normalize_text(text):
    text = unicodedata.normalize("NFD", text)
    return "".join(c for c in text if unicodedata.category(c) != "Mn").strip()


def _long_normalize_name(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    text = text.translate(aliases._KATAKANA_TO_HIRAGANA)
    text = "".join(char for char in unicodedata.normalize("NFD", text)
                   if not aliases._is_diacritic(char))
    return " ".join(unicodedata.normalize("NFC", text).split())


def test_ascii_names_are_normalized_as_the_others():
    rng = random.Random(1213)
    characters = [chr(code) for code in range(128)] + [" "] * 20
    texts = ["".join(rng.choices(characters, k=rng.randint(0, 12)))
             for _ in range(3000)]
    texts += ["Ángel  Ñúñez", " カタカナ ", "Straße", " x "]
    for text in texts:
        assert normalize_text.__wrapped__(text) == _long_normalize_text(text)
        assert aliases.normalize_name(text) == _long_normalize_name(text)
    assert aliases.normalize_name(None) == ""
