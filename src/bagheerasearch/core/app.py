#!/usr/bin/env python3
# flake8: noqa: E501
"""
Bagheera Search Tool - CLI Client
"""

import argparse
import json
import os
import re
import sys
import time
from collections import namedtuple
from datetime import date, timedelta
from bagheerainfo.core.files import replace_file
from bagheerainfo.core.paths import config_dir
from .baloo_library import load_ahead
from .i18n import i18nc
from .quotes import starts_quote

# --- CONFIGURATION ---
PROG_NAME = "Bagheera Search Tool"
PROG_ID = "bagheerasearch"
PROG_VERSION = "2.2.0-beta1"
PROG_BY = "Ignacio Serantes"
PROG_DATE = "2026-12-30"

CONFIG_DIR = config_dir()
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")


# Exit status of a search stopped with Ctrl+C, as the shell gives it (128 and
# the number of the signal): its results are not complete.
CANCELED = 130

# The orders of the results (see BagheeraSearcher.search).
SORT_ORDERS = ("auto", "none", "modified", "filename", "size")


def load_config() -> dict:
    """Loads user configuration from disk."""
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError) as e:
            print(i18nc("@info:shell", "Warning: Could not load config file: %1", e), file=sys.stderr)
    return {}


def save_config(config: dict) -> None:
    """Saves user configuration to disk."""
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with replace_file(CONFIG_FILE) as f:
            json.dump(config, f, indent=4)
    except OSError as e:
        print(i18nc("@info:shell", "Warning: Could not save config file: %1", e), file=sys.stderr)


def print_help_query() -> None:
    """Prints the detailed help for query syntax."""
    from .help_texts import query_syntax_help
    print(query_syntax_help(PROG_NAME, PROG_ID))


def print_version() -> None:
    """Prints version information."""
    print(f"{PROG_NAME} v{PROG_VERSION} - {PROG_DATE}")
    print(
        i18nc("@info:shell", "Copyright (C) %1 by %2 and, mostly, the good people at KDE", PROG_DATE[:4], PROG_BY)
    )


# A SUBQUERY of a query: its operator, its query and its HAVING expression,
# or None.
Subquery = namedtuple("Subquery", ("operator", "query", "having"))


def _clause_at(query: str, index: int) -> str | None:
    """Return the clause keyword that starts at a position, or None."""
    if index and not query[index - 1].isspace():
        return None
    return next(
        (word for word in ("HAVING", "SUBQUERY")
         if query.startswith(word, index)
         and (index + len(word) == len(query) or query[index + len(word)].isspace())),
        None,
    )


def _closing_quote(query: str, index: int) -> int:
    """Return where the quoted text that opens at a position is closed, or
    -1. A backslash escapes the next character."""
    end = index + 1
    while end < len(query):
        if query[end] == "\\":
            end += 1
        elif query[end] == query[index]:
            return end
        end += 1
    return -1


def parse_query_clauses(query: str) -> tuple[str, str | None, list[Subquery]]:
    """Split the query into independently evaluated search sections.

    An apostrophe that is never closed is part of a word ("rock '90s HAVING
    rating>=8").

    Raises:
        ValueError: A double quote that is never closed has a clause after
            it, which may be part of the text or not.
    """
    main_section: dict[str, list[str]] = {"query": [], "having": []}
    current = main_section
    subquery_sections: list[tuple[str, dict[str, list[str]]]] = []
    section = "query"
    start = 0
    i = 0
    while i < len(query):
        char = query[i]
        if char == "\\" and i + 1 < len(query):
            i += 2
            continue
        if char in "\"'" and starts_quote(query, i):
            end = _closing_quote(query, i)
            if end >= 0:
                i = end
            elif char == '"' and any(_clause_at(query, j) for j in range(i + 1, len(query))):
                raise ValueError(i18nc(
                    "@info:shell", "Missing closing quote: %1", query[i:]))
        elif char in "HS":
            keyword = _clause_at(query, i)
            if keyword:
                text = query[start:i].strip()
                operator = "AND"
                if keyword == "SUBQUERY":
                    match = re.search(r"(?:^|\s)(AND NOT|OR EXCLUSIVE|OR NOT|AND|OR|NOT)\s*$", text)
                    if match:
                        operator = match.group(1)
                        text = text[:match.start()].strip()
                if text:
                    current[section].append(text)
                if keyword == "SUBQUERY":
                    current = {"query": [], "having": []}
                    subquery_sections.append((operator, current))
                    section = "query"
                else:
                    section = "having"
                i += len(keyword)
                start = i
                continue
        i += 1

    text = query[start:].strip()
    if text:
        current[section].append(text)

    def join_having(parts: list[str]) -> str | None:
        # Each clause in parentheses: "HAVING a OR b HAVING c" is
        # "(a OR b) AND (c)", not "a OR (b AND c)".
        if len(parts) > 1:
            return " AND ".join(f"({part})" for part in parts)
        return parts[0] if parts else None

    return (
        " ".join(main_section["query"]),
        join_having(main_section["having"]),
        [Subquery(operator, " ".join(parts["query"]), join_having(parts["having"]))
         for operator, parts in subquery_sections],
    )


def parse_search_arguments(parser, argv=None):
    """Parse command options while retaining query words in their original order."""
    argv = sys.argv[1:] if argv is None else argv
    for arg in argv:
        if arg.split("=", 1)[0] in ("--having", "--subquery", "--subquery-having"):
            parser.error(i18nc("@info:shell", "option %1 has been removed; use HAVING or SUBQUERY in the query", arg))

    args, unknown_args = parser.parse_known_args(argv)
    unknown_options = [arg for arg in unknown_args if arg.startswith("-")]
    if unknown_options:
        parser.error(i18nc("@info:shell", "unrecognized arguments: %1", " ".join(unknown_options)))
    return args, unknown_args


def date_problem(year, month=None, day=None) -> str | None:
    """Return why the files of a date cannot be searched, or None.

    Baloo ignores a month 13, and takes a February 31 or a year of five
    digits for another date.

    Args:
        year: The year, as a number or a text.
        month: The month, or None for the whole year.
        day: The day, or None for the whole month.
    """
    parts = [part for part in (year, month, day) if part is not None]
    try:
        date(*map(int, parts), *[1] * (3 - len(parts)))
    except (ValueError, OverflowError):
        return i18nc("@info:shell", "The date does not exist: %1",
                     "-".join(str(part).zfill(2) for part in parts))
    return None


def build_search_request(parser, args, unknown_args):
    """Build the query and options shared by CLI and library clients."""
    query_parts = [args.query] if args.query else []
    query_parts.extend(unknown_args)
    try:
        query_text, having, subqueries = parse_query_clauses(" ".join(query_parts))
    except ValueError as e:
        parser.error(str(e))

    if args.day is not None and args.month is None:
        parser.error(i18nc("@info:shell", "Missing --month (required when --day is used)"))
    if args.month is not None and args.year is None:
        parser.error(i18nc("@info:shell", "Missing --year (required when --month is used)"))
    if args.year is not None:
        problem = date_problem(args.year, args.month, args.day)
        if problem:
            parser.error(problem)
    for option, value in (("--limit", args.limit), ("--offset", args.offset)):
        if value is not None and value < 0:
            parser.error(i18nc("@info:shell", "%1 cannot be negative", option))
    sort = args.sort.lower() if args.sort else None
    if sort and sort not in SORT_ORDERS:
        parser.error(i18nc("@info:shell", "Unknown sorting criteria '%1'; use one of: %2",
                           args.sort, ", ".join(SORT_ORDERS)))

    # With HAVING (or subqueries) results are filtered in Python, so limit
    # and offset must be applied after the filter, not by Baloo.
    paginate_after_filter = bool(subqueries or having)
    main_options = {}
    if not paginate_after_filter:
        if args.limit is not None:
            main_options["limit"] = args.limit
        if args.offset is not None:
            main_options["offset"] = args.offset
    if args.type:
        main_options["type"] = args.type
    if args.directory:
        main_options["directory"] = args.directory
    if args.year is not None:
        main_options["year"] = args.year
    if args.month is not None:
        main_options["month"] = args.month
    if args.day is not None:
        main_options["day"] = args.day
    if sort:
        main_options["sort"] = sort

    other_options = {
        "having": having,
        "id": getattr(args, "id", False),
        "konsole": getattr(args, "konsole", False),
        "null": getattr(args, "null", False),
        "limit": args.limit if paginate_after_filter and args.limit is not None
        else 99999999999,
        "offset": args.offset if paginate_after_filter and args.offset is not None
        else 0,
        "sort": sort,
        "verbose": getattr(args, "verbose", False),
    }
    if subqueries:
        other_options["subqueries"] = subqueries
    return query_text, main_options, other_options


def _expected_value(name: str, operator: str, value: str, expected: str) -> str:
    """Return the text that says what the value of a condition has to be.

    Args:
        name: The property.
        operator: The operator.
        value: The value it is compared with.
        expected: What it has to be (see search_lib.wrong_query_values and
            search_lib.wrong_having_values).
    """
    if expected == "type":
        from ..tools.baloo_tools import FILE_TYPES
        return i18nc("@info:shell what a value has to be", "it must be one of: %1",
                     ", ".join(file_type.capitalize() for file_type in FILE_TYPES))
    if expected == "date":
        return i18nc("@info:shell what a value has to be",
                     "it must be a date, like %1", "2026-01-31")
    if expected == "time":
        return i18nc("@info:shell what a value has to be",
                     "the date has a time too, so use '%1'",
                     f"{name}{'!:' if operator == '!=' else ':'}{value}")
    if expected == "year":
        # The day that was asked for, or any of that year.
        year = re.search(r"[12][0-9]{3}", value)
        day = re.search(r"[12][0-9]{3}-[0-9]{2}-[0-9]{2}", value)
        try:
            day = date.fromisoformat(day[0] if day else "")
        except ValueError:
            day = date(int(year[0]) if year else 2026, 1, 31)
        return i18nc("@info:shell what a value has to be",
                     "it must be a year, like %1, or a range for a day, like %2",
                     f"{name}:{day.year}",
                     f"{name}>={day} {name}<{day + timedelta(1)}")
    number = re.search(r"[0-9]{1,18}", value)
    if expected == "whole number":
        return i18nc("@info:shell what a value has to be",
                     "it must be a whole number, like %1",
                     int(number[0]) if number else 8)
    number = re.search(r"[0-9]+(?:[.,][0-9]+)?", value)
    return i18nc("@info:shell what a value has to be", "it must be a number, like %1",
                 number[0].replace(",", ".") if number else 8)


def condition_warnings(query_text: str, other_options: dict) -> list[str]:
    """Return a warning for each condition of the queries and the HAVING
    expressions that cannot find what it says: those with a name that no file
    has or a value that the property cannot have. Baloo finds nothing for
    them, and HAVING nothing, everything or the wrong files.

    Raises:
        ValueError: A query has a term that only HAVING knows, or a HAVING
            expression has a syntax error.
    """
    subqueries = other_options.get("subqueries") or ()
    # Only a query with an operator compares something.
    queries = [query for query in (query_text, *(item[1] for item in subqueries))
               if query and any(char in query for char in "<>:=")]
    expressions = [expression for expression in (
        other_options.get("having"), *(item[2] for item in subqueries)) if expression]
    warnings = []
    if queries:
        from .search_lib import unknown_query_properties, wrong_query_values
        warnings += [
            i18nc("@info:shell",
                  "Warning: The query compares '%1', which is not a property. "
                  "Quote the text to look for its words", name)
            for query in queries for name in unknown_query_properties(query)]
        warnings += [
            i18nc("@info:shell %2 is what the value has to be",
                  "Warning: The query finds nothing for '%1': %2",
                  f"{name}{operator}{value}",
                  _expected_value(name, operator, value, expected))
            for query in queries
            for name, operator, value, expected in wrong_query_values(query)]
    if expressions:
        from .search_lib import unknown_properties, wrong_having_values
        for expression in expressions:
            for name in unknown_properties(expression):
                from .search_lib import QUERY_ONLY_NAMES
                warnings.append(
                    i18nc("@info:shell",
                          "Warning: HAVING cannot compare '%1': write it in the "
                          "query, before HAVING", name)
                    if name in QUERY_ONLY_NAMES else
                    i18nc("@info:shell",
                          "Warning: HAVING compares '%1', which is not a property", name))
            warnings += [
                i18nc("@info:shell %2 is what the value has to be",
                      "Warning: HAVING has a wrong value in '%1': %2",
                      f"{name}{operator}{value}",
                      _expected_value(name, operator, value, expected))
                for name, operator, value, expected in wrong_having_values(expression)]
    return list(dict.fromkeys(warnings))


def nothing_found_warnings(main_options: dict) -> list[str]:
    """Return a warning for each option that explains a search without
    results."""
    from ..tools.baloo_tools import FILE_TYPES, is_indexed_path
    warnings = []
    file_type = main_options.get("type")
    if file_type and file_type.lower() not in FILE_TYPES:
        warnings.append(i18nc("@info:shell", "Warning: Unknown type '%1'; use one of: %2",
                              file_type, ", ".join(FILE_TYPES)))
    directory = main_options.get("directory")
    if directory:
        from .search_lib import search_folder
        folder = search_folder(directory)
        if folder and not is_indexed_path(folder):
            warnings.append(i18nc(
                "@info:shell", "Warning: The folder %1 is not in the Baloo index", folder))
    return warnings


def run() -> None:
    """The bagheerasearch command: main(), ending the process at once.

    Python takes a tenth of the time of a search to free, one by one, what
    the system frees with the process.
    """
    status = 0
    try:
        main()
    except SystemExit as error:
        if error.code is not None and not isinstance(error.code, int):
            raise
        status = error.code or 0
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except (OSError, ValueError):
        sys.exit(status)
    os._exit(status & 0xFF)


def main() -> None:
    """Main entry point for the CLI tool."""
    try:
        try:
            run_command()
        finally:
            # Here, and not when Python ends, to know if the reader has gone.
            sys.stdout.flush()
    except BrokenPipeError:
        # Silence errors when used with 'head' or 'less' and the pipe is closed
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        sys.exit(1)


def run_command() -> None:
    """Runs the command line: a search, the help or the version."""
    if not {"-h", "--help", "--help-query", "--version"}.intersection(sys.argv):
        load_ahead()
    # argparse makes a formatter for each option added, and with the default
    # one each asks for the width of the terminal, which only the help needs.
    parser = argparse.ArgumentParser(
        description=i18nc("@info:shell", "An improved search tool for Baloo"),
        formatter_class=lambda prog: argparse.HelpFormatter(prog, width=80)
    )
    parser.add_argument("query", nargs="?", help=i18nc(
        "@info:shell",
        "query [HAVING expression] [[operator] SUBQUERY query [HAVING expression]]..."))
    parser.add_argument("-d", "--directory", help=i18nc("@info:shell", "limit search to specified directory tree"))
    parser.add_argument("-i", "--id", action="store_true", help=i18nc("@info:shell", "show document IDs"))
    parser.add_argument("-k", "--konsole", action="store_true", help=i18nc("@info:shell", "show files using file:/ and quotes"))
    parser.add_argument("-l", "--limit", type=int, help=i18nc("@info:shell", "the maximum number of results"))
    parser.add_argument("-o", "--offset", type=int, help=i18nc("@info:shell", "offset from which to start the search"))
    parser.add_argument("-0", "--null", action="store_true", help=i18nc(
        "@info:shell", "end each result with a null character instead of a new line, "
        "writing it as soon as it is found"))
    parser.add_argument("-s", "--sort", help=i18nc("@info:shell", "sorting criteria <auto|none|modified|filename|size>"))
    parser.add_argument("-t", "--type", help=i18nc("@info:shell", "type of Baloo data to be searched"))
    parser.add_argument("-v", "--verbose", action="store_true", help=i18nc("@info:shell", "Verbose mode"))
    parser.add_argument("--no-aliases", action="store_true",
                        help=i18nc("@info:shell", "search the tags and names as written, without their aliases"))

    parser.add_argument("--day", type=int, help=i18nc("@info:shell", "filter by the day of modification, --month is required"))
    parser.add_argument("--month", type=int, help=i18nc("@info:shell", "filter by the month of modification, --year is required"))
    parser.add_argument("--year", type=int, help=i18nc("@info:shell", "filter by the year of modification"))

    parser.add_argument("--help-query", action="store_true", help=i18nc("@info:shell", "show query syntax help"))
    parser.add_argument("--version", action="store_true", help=i18nc("@info:shell", "show version information"))

    parser.formatter_class = argparse.HelpFormatter

    args, unknown_args = parse_search_arguments(parser)

    if args.version:
        print_version()
        return

    if args.help_query:
        print_help_query()
        return

    query_text, main_options, other_options = build_search_request(parser, args, unknown_args)
    if not query_text and not other_options.get("subqueries") and not args.type \
            and not args.directory and args.year is None:
        parser.print_help()
        return

    from bagheerainfo.core.paths import migrate_legacy_dirs
    migrate_legacy_dirs()

    # Configuration and Sort restoring
    user_config = load_config()
    # if args.sort:
    #     if user_config.get("last_sort_order") != args.sort:
    #         user_config["last_sort_order"] = args.sort
    #         save_config(user_config)
    # elif "last_sort_order" in user_config:
    #     args.sort = user_config["last_sort_order"]

    # Tags and people are found by any of their names (see alias_tools and
    # entity_tools). The names of the people are read only for a query with
    # person terms.
    from ..tools.alias_tools import expand_tag_aliases, load_alias_index
    from ..tools.entity_tools import (
        catalog_is_current, entity_loaders, expand_entity_terms, mentions_entities)
    start_time = time.time()
    alias_index = entity_index = entity_catalog = None
    if not args.no_aliases:
        alias_index = load_alias_index()
        entity_index, entity_catalog = entity_loaders(alias_index)

    if other_options["verbose"]:
        print(i18nc("@info:shell", "Query: '%1'", query_text))
        expanded_query = query_text
        if mentions_entities(query_text):
            # Read once, for the searcher too.
            catalog = entity_catalog and entity_catalog()
            expanded_query = expand_entity_terms(
                query_text, entity_index and entity_index(), catalog,
                catalog_is_current(catalog))
        expanded_query = expand_tag_aliases(expanded_query, alias_index)
        if expanded_query != query_text:
            print(i18nc("@info:shell", "Query with aliases: '%1'", expanded_query))
        print(i18nc("@info:shell", "Main Options: %1", main_options))
        print(i18nc("@info:shell", "Other Options: %1", other_options))
        print("-" * 30)

    try:
        from .search_lib import BagheeraSearcher
        searcher = BagheeraSearcher(
            alias_index=alias_index, entity_index=entity_index,
            entity_catalog=entity_catalog)
        files_count = 0
        for warning in condition_warnings(query_text, other_options):
            print(warning, file=sys.stderr)

        # Pre-cache constant flags and formatting strings for the loop
        show_id = other_options["id"]
        use_konsole = other_options["konsole"]
        id_fmt = i18nc("@info:shell %1 is the Baloo document ID", " [ID: %1]")
        # With --null the reader is another program (xargs -0, the Dolphin
        # search): each result goes to it at once, even through a pipe.
        end = "\0" if other_options["null"] else "\n"
        flush = other_options["null"]
        write = sys.stdout.write

        # What Baloo gives at once is written at once.
        paths = None
        if not (show_id or use_konsole):
            paths = searcher.search_paths(query_text, main_options, other_options)
        if paths:
            sys.stdout.flush()
            separator = end.encode()
            sys.stdout.buffer.write(separator.join(paths) + separator)
            files_count = len(paths)

        # Consume the library generator
        for item in searcher.search(query_text, main_options, other_options) \
                if paths is None else ():
            path = item["path"]
            output = f"file:/'{path}'" if use_konsole else path
            if show_id:
                output = f"{output}{id_fmt.replace('%1', str(item['id']))}"

            write(f"{output}{end}")
            if flush:
                sys.stdout.flush()
            files_count += 1

        if files_count == 0:
            for warning in nothing_found_warnings(main_options):
                print(warning, file=sys.stderr)

        if other_options["verbose"]:
            elapsed = time.time() - start_time
            if files_count == 0:
                print(i18nc("@info:shell", "No results found."))
            else:
                print(i18nc("@info:shell", "Total: %1 files found in %2 seconds.", files_count, format(elapsed, ".2f")))

    except FileNotFoundError as e:
        print(e, file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        # Capture Ctrl+C inside main for an immediate and clean exit
        print(i18nc("@info:shell", "\nSearch canceled at user request."), file=sys.stderr)
        sys.exit(CANCELED)
    except BrokenPipeError:
        raise  # See main.
    except Exception as e:
        print(i18nc("@info:shell", "Error executing search: %1", e), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        # Backup in case the interruption occurs outside the main block of main
        print(i18nc("@info:shell", "\nSearch canceled at user request."), file=sys.stderr)
        try:
            sys.exit(CANCELED)
        except SystemExit:
            os._exit(CANCELED)
    except Exception as e:
        print(i18nc("@info:shell", "Critical error: %1", e), file=sys.stderr)
        sys.exit(1)
