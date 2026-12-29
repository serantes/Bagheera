"""
Translation helpers following the KDE (KI18n) conventions.

User-visible strings are written in English in the source code and wrapped
in one of the KI18n-named helpers (``i18n``, ``i18nc``, ``i18np``,
``i18ncp``). Translations live in gettext catalogs for the
``bagheeraview`` domain (``po/<lang>/bagheeraview.po`` in the source tree,
compiled to ``<localedir>/<lang>/LC_MESSAGES/bagheeraview.mo``).

Placeholders use the KDE syntax ``%1``, ``%2``... and are filled with the
extra positional arguments of each call.

By default the language follows the system (``LANGUAGE``, ``LC_ALL``,
``LC_MESSAGES`` and ``LANG``), like any KDE application. ``set_language()``
lets the application override it with a language chosen by the user.
"""
import gettext
import os
import re

from bagheerainfo.core.log import LazyLogger

logger = LazyLogger(__name__)

TRANSLATION_DOMAIN = "bagheeraview"
SYSTEM_LANGUAGE = "system"

# Catalogs compiled next to the package (source tree and pip installs).
PACKAGE_LOCALE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "locale")

_PLACEHOLDER = re.compile(r"%(\d+)")
_translations: gettext.NullTranslations | None = None


def _locale_dirs() -> list[str]:
    """Return the directories searched for compiled catalogs, in order."""
    dirs = [PACKAGE_LOCALE_DIR]
    data_home = os.environ.get("XDG_DATA_HOME") or os.path.expanduser(
        "~/.local/share")
    data_dirs = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    for base in [data_home, *data_dirs.split(":")]:
        if base:
            dirs.append(os.path.join(base, "locale"))
    return dirs


def _load_translations(languages: list[str] | None) -> gettext.NullTranslations:
    """Load the catalog for the given languages, or the system ones if None.

    Args:
        languages: Ordered list of language codes, or None to let gettext
            read them from the environment.

    Returns:
        The translations object; a ``NullTranslations`` (English) when no
        catalog matches.
    """
    for locale_dir in _locale_dirs():
        if gettext.find(TRANSLATION_DOMAIN, locale_dir, languages):
            try:
                return gettext.translation(
                    TRANSLATION_DOMAIN, locale_dir, languages)
            except OSError:
                logger.warning("Cannot read translation catalog in %s",
                               locale_dir, exc_info=True)
    return gettext.NullTranslations()


def set_language(language: str | None = None) -> None:
    """Select the language used for translations.

    Args:
        language: A language code such as ``"es"`` or ``"gl_ES"``.
            ``None``, an empty string or ``"system"`` follow the system
            locale. ``"en"`` (the source language) disables translations.
    """
    global _translations
    if not language or language == SYSTEM_LANGUAGE:
        _translations = _load_translations(None)
    elif language.split("_")[0] == "en":
        _translations = gettext.NullTranslations()
    else:
        _translations = _load_translations([language])


def current_language() -> str:
    """Return the language code of the loaded catalog (``"en"`` if none)."""
    info = _catalog().info()
    return info.get("language", "en") or "en"


def _catalog() -> gettext.NullTranslations:
    """Return the active catalog, loading the default one on first use.

    The default is the language in the ``BAGHEERA_LANG`` environment
    variable, or the system language when it is not set.
    """
    if _translations is None:
        set_language(os.getenv("BAGHEERA_LANG"))
    return _translations


def _substitute(text: str, args: tuple) -> str:
    """Replace the KDE-style ``%N`` placeholders of text with args."""
    if not args:
        return text

    def replace(match: re.Match) -> str:
        index = int(match.group(1))
        if 0 < index <= len(args):
            return str(args[index - 1])
        return match.group(0)

    return _PLACEHOLDER.sub(replace, text)


def i18n(text: str, *args) -> str:
    """Translate text and fill its ``%N`` placeholders with args."""
    if not text:
        # gettext maps the empty msgid to the catalog header.
        return text
    return _substitute(_catalog().gettext(text), args)


def i18nc(context: str, text: str, *args) -> str:
    """Translate text in the given context and fill its placeholders.

    Args:
        context: Disambiguation context, usually a KDE semantic marker
            such as ``"@action:button"`` or ``"@info:tooltip"``.
        text: English source text.
        *args: Values for the ``%1``, ``%2``... placeholders.

    Returns:
        The translated, substituted text.
    """
    if not text:
        return text
    return _substitute(_catalog().pgettext(context, text), args)


def i18np(singular: str, plural: str, number: int, *args) -> str:
    """Translate a plural message; ``%1`` is number, ``%2``... are args."""
    return _substitute(_catalog().ngettext(singular, plural, number),
                       (number, *args))


def i18ncp(context: str, singular: str, plural: str, number: int,
           *args) -> str:
    """Translate a plural message in a context; ``%1`` is number."""
    return _substitute(
        _catalog().npgettext(context, singular, plural, number),
        (number, *args))


class KLazyLocalizedString(str):
    """English text marked for translation and translated on demand.

    Equivalent to KDE's ``KLazyLocalizedString`` (created with
    ``kli18nc()``): it is meant for tables defined at import time whose
    texts must be extracted for translation but translated only when
    shown. The string value itself is the English text, so it can be
    stored in configuration files, compared and used as a key.
    """

    def __new__(cls, context: str, text: str, args: tuple = ()):
        """Create the lazy string; see ``kli18nc()`` for the arguments."""
        obj = super().__new__(cls, _substitute(text, args))
        obj.context = context
        obj.text = text
        obj.args = args
        return obj

    def to_string(self) -> str:
        """Return the text translated to the current language."""
        return i18nc(self.context, self.text, *self.args)


def kli18nc(context: str, text: str, *args) -> KLazyLocalizedString:
    """Mark text for translation without translating it yet.

    Args:
        context: Disambiguation context (a KDE semantic marker).
        text: English source text.
        *args: Values for the ``%N`` placeholders, applied on translation.

    Returns:
        A ``KLazyLocalizedString``; call ``to_string()`` to translate it.
    """
    return KLazyLocalizedString(context, text, args)


def translated(text: str) -> str:
    """Translate text if it is a ``KLazyLocalizedString``; return it as is otherwise."""
    if isinstance(text, KLazyLocalizedString):
        return text.to_string()
    return text
