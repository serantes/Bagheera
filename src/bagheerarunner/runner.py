"""D-Bus runner for Plasma, backed by Bagheera Search."""

import argparse
import configparser
import csv
import functools
import os
import re
import signal
from datetime import date, timedelta
from importlib.resources import files
from itertools import islice
from pathlib import Path
import subprocess
import sys
import time
from urllib.parse import quote, unquote, urlencode

import dbus
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import Gio, GLib

from bagheerasearch.core.app import parse_query_clauses
from bagheerasearch.core.i18n import i18nc
from bagheerasearch.core.query_parser_lib import parse_date
from bagheerasearch.core.search_lib import BagheeraSearcher
from bagheerasearch.tools.alias_tools import load_alias_index
from bagheerasearch.tools.entity_tools import load_entity_index, load_harvest_catalog


SERVICE = "org.kde.runners.bagheera"
INTERFACE = "org.kde.krunner1"
# KRunner shows 15 rows at most, and shares them among the categories: files in
# a category of their own, after the link to the full search, were cut to 5.
MAX_RESULTS = 15
CATEGORY = "Bagheera"
# The service stops after this time without calls, so that it uses no memory
# while KRunner is not used; D-Bus starts it again with the next call.
IDLE_SECONDS = 120
HELP = "search help"
KRUNNER = "krunner:/"
GUI = "bagheera-search:/"
DOLPHIN = "filenamesearch:?"
HELP_WINDOW = "bagheera-help:/"

_COMMON_PROPERTIES = "filename, mimetype, modified, rating, tags, userComment"
_TYPE_PROPERTIES = {
    "archive": "",
    "audio": (
        "Album, AlbumArtist, Artist, BitRate, Channels, Comment, Composer, Duration, "
        "Genre, Lyricist, ReleaseYear, SampleRate, TrackNumber"),
    "document": (
        "Author, Copyright, CreationDate, Generator, Keywords, Language, LineCount, "
        "PageCount, Publisher, Subject, Title, WordCount"),
    "folder": "",
    "image": (
        "Width, Height, ImageDateTime, ImageMake, ImageModel, ImageOrientation, "
        "PhotoDateTimeOriginal, PhotoFNumber, PhotoExposureTime, PhotoFocalLength, "
        "PhotoGpsLatitude, PhotoGpsLongitude, PhotoISOSpeedRatings"),
    "presentation": "Author, Copyright, CreationDate, Generator, Keywords, Language, PageCount, Title, WordCount",
    "spreadsheet": "Author, Copyright, CreationDate, Generator, Keywords, Language, PageCount, Title, WordCount",
    "text": "",
    "video": "AspectRatio, FrameRate, Height, Width",
    "special": "person, musician, folder, resolution",
}

# Quoted text must be consumed first, so property-like words in values are
# never expanded as terms.
_LEGACY_TERMS = re.compile(
    r"""(?P<quoted>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|"""
    r"""(?<![^\s(])(?P<prop>folder|resolution)\s*(?P<op>==|>=|<=|=|:|>|<)\s*"""
    r"""(?P<value>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\s()]+)""", re.IGNORECASE)


def _legacy_properties(query):
    def expand(match):
        if match.group("prop") is None:
            return match.group(0)
        prop, op, value = (match.group("prop").lower(), match.group("op"),
                           match.group("value"))
        if prop == "folder" and op in (":", "="):
            return f"(type:folder AND filename{op}{value})"
        dimensions = re.fullmatch(r"(\d+)[xX](\d+)", value.strip("\"'"))
        if prop == "resolution" and dimensions:
            return f"(width{op}{dimensions[1]} AND height{op}{dimensions[2]})"
        return match.group(0)

    return _LEGACY_TERMS.sub(expand, query)


def _legacy_aliases(query):
    path = Path.home() / ".config/bagheera/aliases"
    if not path.exists():
        return query
    aliases = {}
    with path.open(newline="", encoding="utf-8") as source:
        for line, row in enumerate(csv.reader(source), 1):
            if not row:
                continue
            if len(row) != 2 or not row[0].strip():
                raise ValueError(f"Invalid alias at {path}:{line}")
            aliases[row[0].strip().strip("\"'")] = row[1].strip().strip("\"'")
    token = re.compile(r""""(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\s():=<>!]+|[():=<>!]|\s+""")
    parts = token.findall(query)
    for index, part in enumerate(parts):
        if part.isspace() or part in "():=<>!" or part in (
                "AND", "OR", "NOT", "HAVING", "SUBQUERY", "EXCLUSIVE"):
            continue
        following = next((p for p in parts[index + 1:] if not p.isspace()), "")
        if following in (":", "=", "<", ">", "!"):
            continue
        value = aliases.get(part.strip("\"'"))
        if value is not None:
            if '"' in value:
                raise ValueError(f'Alias value in {path} contains a double quote')
            parts[index] = f'"{value}"'
    return "".join(parts)


def _match(data, text, icon, category, subtext="", *, kind=30,
           actions="", multiline=False, urls=()):
    return (data, text, icon, kind, 1.0, {
        "category": category, "subtext": subtext, "actions": actions,
        "multiline": multiline, "urls": dbus.Array(urls, signature="s"),
    })


def _in_order(matches):
    """Give the results a decreasing relevance.

    KRunner sorts the results of a category by relevance, and those with the
    same one by name, backwards.
    """
    return [(*match[:4], 1.0 - index / 100, match[5])
            for index, match in enumerate(matches)]


def _help_matches(query):
    category = i18nc("@title", "Search help")
    if query == HELP + " examples":
        examples = (
            'type:Image MODIFIED LAST 2 WEEKS',
            'report HAVING NOT tags:Draft',
            'type:Image HAVING width>height',
            'KDE SUBQUERY Baloo OR SUBQUERY Bagheera',
            'person:"Ada Lovelace"',
            'modified today',
            'recently used',
        )
        return [_match(KRUNNER + quote(example, safe=""), example,
                       "help-contents", category, kind=70, actions="showKRunner")
                for example in examples]
    if query == HELP + " full":
        return [_match(HELP_WINDOW,
                       i18nc("@info", "Show complete Bagheera Search help"),
                       "help-contents", category, kind=70)]
    if query in (HELP + " type", HELP + " types"):
        return [_match(KRUNNER + quote(HELP + " type " + name, safe=""),
                       name.title(), "help-contents", category, kind=70,
                       actions="showKRunner") for name in _TYPE_PROPERTIES]
    if query.startswith(HELP + " type "):
        name = query[len(HELP + " type "):].lower()
        if name not in _TYPE_PROPERTIES:
            return _help_matches(HELP + " types")
        text = f"{name.title()}: {_COMMON_PROPERTIES}"
        if _TYPE_PROPERTIES[name]:
            text += "\n" + _TYPE_PROPERTIES[name]
        text += "\n" + i18nc("@info", "For all properties, use search help full.")
        return [_match("", text, "help-contents", category, kind=50, multiline=True)]
    if query == HELP + " bagheera":
        topics = [
            i18nc("@info", "HAVING filters results: NOT, !=, !:, case-sensitive == and comparisons "
                  "like width>height. Without a property, a word matches the path."),
            i18nc("@info", "SUBQUERY searches inside matching folders. AND, OR, AND NOT and OR EXCLUSIVE "
                  "combine subqueries; HAVING can filter each search."),
            i18nc("@info", "Use MODIFIED TODAY, MODIFIED LAST 2 WEEKS or MODIFICADO HACE 3 MESES. "
                  "Tag aliases and person and musician names are expanded."),
            i18nc("@info", "The old folder and resolution properties and aliases from ~/.config/bagheera/aliases "
                  "are supported. Use search help full for complete details."),
        ]
        return [_match("", text, "help-contents", category, kind=50, multiline=True)
                for text in topics]
    entries = [
        (i18nc("@info", "Search with Bagheera: use HAVING for exclusions and "
               "SUBQUERY to combine searches inside folders. Dates, tag aliases "
               "and person names are supported."),
         HELP + " bagheera"),
        (i18nc("@info", "Show search examples"), HELP + " examples"),
        (i18nc("@info", "Show supported types and properties"), HELP + " types"),
    ]
    matches = [_match(KRUNNER + quote(command, safe=""), text, "help-contents",
                      category, kind=70, actions="showKRunner")
               for text, command in entries]
    return matches + _help_matches(HELP + " full")


def _link(uri, text, icon):
    return _match(uri, text, icon, CATEGORY, kind=70, urls=[uri])


def _recent_matches():
    return [
        _link("recentlyused:/", i18nc("@item", "Recently used files and locations"),
              "folder-open-recent"),
        _link("recentlyused:/files", i18nc("@item", "Recently used files"),
              "document-open-recent"),
        _link("recentlyused:/locations", i18nc("@item", "Recently used locations"),
              "folder-open-recent"),
    ]


# What parse_date makes of a whole date expression, such as MODIFIED TODAY.
_DATE_CLAUSE = re.compile(r"modified=\S+|\(modified[^()]*\)")


def _timeline(query, today):
    """Return the results of a lowercase "modified" shortcut.

    Args:
        query (str): The query, whose first word is "modified".
        today (date): The current day.

    Returns:
        tuple[list, str | None] | None: The timeline links and the
        Bagheera query to search, if any; None when the query is not a
        shortcut but an ordinary search, such as "modified photos".
    """
    suffix = " ".join(query[len("modified"):].lower().split())
    days = {"today": 0, "yesterday": 1, "two days ago": 2}

    def link(day):
        return _link(f"timeline:/{day:%Y-%m}/{day.isoformat()}/",
                     day.isoformat(), "view-calendar")

    if not suffix:
        links = [_link("timeline:/", i18nc("@item", "Modified files calendar"),
                       "view-calendar")]
        links += [link(today - timedelta(days=offset)) for offset in range(3)]
        return links, None
    if suffix[0] in "<>":
        return [], query
    if suffix in days:
        day = today - timedelta(days=days[suffix])
    else:
        try:
            day = date.fromisoformat(suffix.lstrip(":=").strip())
        except ValueError:
            # The dates of Bagheera Search are written in uppercase, and the
            # old runner said "current week" instead of "this week".
            search = "MODIFIED " + re.sub(r"^current\b", "this", suffix).upper()
            if _DATE_CLAUSE.fullmatch(parse_date(search)):
                return [], search
            return None
    return [link(day)], f"modified={day.isoformat()}"


def _error_match(error):
    """Return a result, which opens nothing, with the error of a query."""
    return _match("", str(error), "dialog-error", i18nc("@title", "Search error"),
                  kind=50, multiline=True)


class Runner(dbus.service.Object):
    """The D-Bus object that KRunner asks for results.

    Args:
        full_search (str): The application that opens the full searches,
            "dolphin" or "bagheeragui".
    """

    SUPPORTS_MULTIPLE_OBJECT_PATHS = True
    # The main loop that the idle time stops, once run() has started it.
    loop = None
    _idle_source = None

    def __init__(self, full_search="dolphin"):
        self._bus_name = dbus.service.BusName(SERVICE, dbus.SessionBus())
        super().__init__(self._bus_name, "/runner")
        self.add_to_connection(self._bus_name.get_bus(), "/App")
        self.full_search = full_search

    def run(self):
        """Attend the calls until Quit or the idle time."""
        self.loop = GLib.MainLoop()
        self._restart_idle_time()
        self.loop.run()

    def _restart_idle_time(self):
        if self.loop is None:
            return
        if self._idle_source is not None:
            GLib.source_remove(self._idle_source)
        self._idle_source = GLib.timeout_add_seconds(IDLE_SECONDS, self._stop_idle)

    def _stop_idle(self):
        """Give up the name and stop, after answering the calls on their way.

        Without the name, a new call starts another service instead of being
        lost in this one.
        """
        self._idle_source = None
        loop, self.loop = self.loop, None
        self._bus_name.get_bus().release_name(SERVICE)
        GLib.timeout_add(500, loop.quit)
        return GLib.SOURCE_REMOVE

    def _search(self, query, limit):
        if not limit:
            return []
        aliases = load_alias_index()
        entities = load_entity_index(alias_index=aliases)
        searcher = BagheeraSearcher(
            alias_index=aliases, entity_index=entities,
            entity_catalog=functools.partial(load_harvest_catalog, entities))
        main, having, subqueries = parse_query_clauses(query)
        options = {"having": having, "limit": limit}
        if subqueries:
            options["subqueries"] = subqueries
        main_options = {} if having or subqueries else {"limit": limit}
        results = searcher.search(main, main_options, options)
        matches = []
        for item in islice(results, limit):
            path = Path(item["path"])
            uri = path.as_uri()
            folder = path.is_dir()
            if folder:
                icon = "folder"
            else:
                content_type, _ = Gio.content_type_guess(path.name, None)
                names = Gio.content_type_get_icon(content_type).get_names()
                icon = names[0] if names else "text-x-generic"
            matches.append(_match(
                uri, path.name or str(path), icon,
                CATEGORY, str(path.parent), actions="openFolder", urls=[uri]))
        return matches

    @dbus.service.method(INTERFACE, in_signature="s", out_signature="a(sssida{sv})")
    def Match(self, query):
        """Return the results of a query; a wrong query gives its error."""
        query = str(query).strip()
        if not query:
            return []
        try:
            return _in_order(self._matches(query))
        except ValueError as error:
            # KRunner asks while the query is being written: an unfinished
            # HAVING is not a failure of the service.
            return [_error_match(error)]
        finally:
            # A long search does not count as idle time.
            self._restart_idle_time()

    def _matches(self, query):
        shortcut = " ".join(query.lower().split())
        if shortcut == HELP or shortcut.startswith(HELP + " "):
            return _help_matches(shortcut)
        if shortcut == "recently used":
            links = _recent_matches()
            return links + self._search("MODIFIED TODAY", MAX_RESULTS - len(links))
        # In uppercase it is the syntax of Bagheera Search, not a shortcut.
        if shortcut.split()[0] == "modified" and not query.startswith("MODIFIED "):
            timeline = _timeline(query, date.today())
            if timeline is not None:
                links, search = timeline
                return links + (self._search(search, MAX_RESULTS - len(links))
                                if search else [])
        query = _legacy_properties(_legacy_aliases(query))
        results = self._search(query, MAX_RESULTS - 1)
        if not results:
            return []
        if self.full_search == "bagheeragui":
            target = GUI + quote(query, safe="")
            label = i18nc("@item", "Open full search in Bagheera")
        else:
            target = DOLPHIN + urlencode({
                "search": query,
                "checkContent": "yes",
                "url": "file:///",
                "title": i18nc("@title:window", "Files containing “%1”", query),
            }, quote_via=quote)
            label = i18nc("@item", "Open full search in Dolphin")
        link = _match(target, label,
                      "system-search", CATEGORY)
        return [link, *results]

    @dbus.service.method(INTERFACE, out_signature="a(sss)")
    def Actions(self):
        """Return the actions of the results: id, text and icon."""
        self._restart_idle_time()
        return [
            ("openFolder", i18nc("@action", "Open containing folder"), "document-open-folder"),
            ("showKRunner", i18nc("@action", "Show in KRunner"), "krunner"),
        ]

    @dbus.service.method(INTERFACE, in_signature="ss")
    def Run(self, data, action_id):
        """Open a result, or run one of its actions.

        Args:
            data (str): The identifier given by Match.
            action_id (str): The action (see Actions); empty to open it.
        """
        self._restart_idle_time()
        data, action_id = str(data), str(action_id)
        if not data:
            return
        if data.startswith(KRUNNER):
            command = unquote(data[len(KRUNNER):])

            def show():
                bus = dbus.SessionBus()
                runner = bus.get_object("org.kde.krunner", "/App")
                runner.querySingleRunner("bagheera", command,
                                         dbus_interface="org.kde.krunner.App")
                return False

            GLib.timeout_add(500, show)
        elif data.startswith(GUI):
            subprocess.Popen([sys.executable, "-m", "bagheeragui", "--query",
                              unquote(data[len(GUI):])], start_new_session=True)
        elif data == HELP_WINDOW:
            subprocess.Popen([sys.executable, "-m", "bagheerarunner.help"],
                             start_new_session=True)
        elif data.startswith(DOLPHIN):
            subprocess.Popen(["dolphin", data], start_new_session=True)
        else:
            if action_id == "openFolder" and data.startswith("file:"):
                parent = Gio.File.new_for_uri(data).get_parent()
                if parent is not None:
                    data = parent.get_uri()
            subprocess.Popen(["kde-open", data], start_new_session=True)

    @dbus.service.method(SERVICE, in_signature="", out_signature="")
    def Quit(self):
        """Stop the service; D-Bus starts it again when it is needed."""
        if self.loop is not None:  # Otherwise it is already stopping.
            self.loop.quit()


def _registration_paths():
    data_home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    if not data_home.is_absolute():
        raise ValueError("XDG_DATA_HOME must be an absolute path")
    return (data_home / "krunner/dbusplugins/plasma-runner-bagheera.desktop",
            data_home / "dbus-1/services/org.kde.runners.bagheera.service")


def _wait_until_gone(bus, owner, seconds=5):
    """Return whether a D-Bus connection closes before a time limit."""
    deadline = time.monotonic() + seconds
    while bus.name_has_owner(owner):
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.05)
    return True


def _stop_running_service():
    """Stop the current owner without activating an inactive service.

    A service that does not answer, because it is busy with a long search,
    is terminated: it only reads, so nothing is lost.

    Raises:
        TimeoutError: If the service is still running.
    """
    bus = dbus.SessionBus()
    try:
        owner = bus.get_name_owner(SERVICE)
    except dbus.DBusException as error:
        if error.get_dbus_name() == "org.freedesktop.DBus.Error.NameHasNoOwner":
            return
        raise
    try:
        app = bus.get_object(owner, "/App", introspect=False)
        app.Quit(dbus_interface=SERVICE, timeout=5)
        if _wait_until_gone(bus, owner):
            return
    except dbus.DBusException:
        pass
    try:
        pid = bus.call_blocking(
            dbus.BUS_DAEMON_NAME, dbus.BUS_DAEMON_PATH, dbus.BUS_DAEMON_IFACE,
            "GetConnectionUnixProcessID", "s", (owner,))
        os.kill(int(pid), signal.SIGTERM)
    except (dbus.DBusException, ProcessLookupError):
        pass  # It has just stopped.
    if not _wait_until_gone(bus, owner):
        raise TimeoutError("Bagheera runner did not stop")


def install(full_search="dolphin"):
    """Register this interpreter and the runner in the user's XDG data home."""
    desktop, service = _registration_paths()
    desktop.parent.mkdir(parents=True, exist_ok=True)
    service.parent.mkdir(parents=True, exist_ok=True)
    desktop.write_text(files("bagheerarunner").joinpath(desktop.name).read_text(encoding="utf-8"),
                       encoding="utf-8")
    executable = sys.executable.replace("\\", "\\\\").replace('"', '\\"')
    service.write_text(f'[D-BUS Service]\nName={SERVICE}\n'
                       f'Exec="{executable}" -m bagheerarunner.runner '
                       f'--full-search {full_search}\n', encoding="utf-8")
    _stop_running_service()
    print(f"Installed {desktop} and {service}")


def uninstall():
    """Remove only this runner's user registration, not a system package."""
    desktop, service = _registration_paths()
    existing = []
    for path, section, expected in (
        (desktop, "Desktop Entry", {"X-Plasma-DBusRunner-Service": SERVICE,
                                    "X-KDE-PluginInfo-Name": "bagheera"}),
        (service, "D-BUS Service", {"Name": SERVICE}),
    ):
        if path.is_symlink():
            raise ValueError(f"Refusing to remove a symbolic link: {path}")
        if not path.exists():
            continue
        config = configparser.ConfigParser(interpolation=None)
        config.read_string(path.read_text(encoding="utf-8"))
        if not config.has_section(section) or any(
                config.get(section, key, fallback=None) != value
                for key, value in expected.items()):
            raise ValueError(f"Not a Bagheera runner registration: {path}")
        if path == service and "-m bagheerarunner.runner" not in config.get(
                section, "Exec", fallback=""):
            raise ValueError(f"Not a Bagheera runner user service: {path}")
        existing.append(path)
    for path in existing:
        path.unlink()
        print(f"Removed {path}")
    if not existing:
        print("No Bagheera runner user registration found")


def main():
    """Run the service, or register it for the current user."""
    parser = argparse.ArgumentParser(description="Bagheera KRunner service")
    registration = parser.add_mutually_exclusive_group()
    registration.add_argument("--install", action="store_true",
                              help="register this interpreter for the current user")
    registration.add_argument("--uninstall", action="store_true",
                              help="remove the current user's runner registration")
    parser.add_argument("--full-search", choices=("dolphin", "bagheeragui"),
                        help="application for full searches (default: dolphin)")
    args = parser.parse_args()
    if args.uninstall and args.full_search:
        parser.error("--full-search cannot be used with --uninstall")
    if args.install:
        install(args.full_search or "dolphin")
        return
    if args.uninstall:
        uninstall()
        return
    DBusGMainLoop(set_as_default=True)
    Runner(args.full_search or "dolphin").run()


if __name__ == "__main__":
    main()
