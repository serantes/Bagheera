#!/usr/bin/env python3
# flake8: noqa: E501
"""
Bagheera Search Tool - CLI Client
"""

import argparse
import functools
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Tuple
from .help_texts import query_syntax_help
from .i18n import i18nc

# --- CONFIGURATION ---
PROG_NAME = "Bagheera Search Tool"
PROG_ID = "bagheerasearch"
PROG_VERSION = "2.0.0-beta1"
PROG_BY = "Ignacio Serantes"
PROG_DATE = "2026-12-10"

CONFIG_DIR = Path.home() / ".config" / PROG_ID
CONFIG_FILE = CONFIG_DIR / "config.json"


def load_config() -> dict:
    """Loads user configuration from disk."""
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError) as e:
            print(i18nc("@info:shell", "Warning: Could not load config file: %1", e), file=sys.stderr)
    return {}


def save_config(config: dict) -> None:
    """Saves user configuration to disk."""
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(config, f, indent=4)
    except OSError as e:
        print(i18nc("@info:shell", "Warning: Could not save config file: %1", e), file=sys.stderr)


def print_help_query() -> None:
    """Prints the detailed help for query syntax."""
    print(query_syntax_help(PROG_NAME, PROG_ID))


def print_version() -> None:
    """Prints version information."""
    print(f"{PROG_NAME} v{PROG_VERSION} - {PROG_DATE}")
    print(
        i18nc("@info:shell", "Copyright (C) %1 by %2 and, mostly, the good people at KDE", PROG_DATE[:4], PROG_BY)
    )


class Subquery(NamedTuple):
    operator: str
    query: str
    having: Optional[str]


def parse_query_clauses(query: str) -> Tuple[str, Optional[str], List[Subquery]]:
    """Split the query into independently evaluated search sections."""
    main_section: Dict[str, List[str]] = {"query": [], "having": []}
    current = main_section
    subquery_sections: List[Tuple[str, Dict[str, List[str]]]] = []
    section = "query"
    quote = None
    start = 0
    i = 0
    while i < len(query):
        char = query[i]
        if char == "\\" and i + 1 < len(query):
            i += 2
            continue
        if quote:
            if char == quote:
                quote = None
        elif char == '"' or (char == "'" and
                             (i == 0 or query[i - 1].isspace() or query[i - 1] in "=!:<>")):
            quote = char
        elif i == 0 or query[i - 1].isspace():
            keyword = next(
                (word for word in ("HAVING", "SUBQUERY")
                 if query.startswith(word, i)
                 and (i + len(word) == len(query) or query[i + len(word)].isspace())),
                None,
            )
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

    def join_having(parts: List[str]) -> Optional[str]:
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


def build_search_request(parser, args, unknown_args):
    """Build the query and options shared by CLI and library clients."""
    query_parts = [args.query] if args.query else []
    query_parts.extend(unknown_args)
    query_text, having, subqueries = parse_query_clauses(" ".join(query_parts))

    if args.day is not None and args.month is None:
        parser.error(i18nc("@info:shell", "Missing --month (required when --day is used)"))
    if args.month is not None and args.year is None:
        parser.error(i18nc("@info:shell", "Missing --year (required when --month is used)"))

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
    if args.sort:
        main_options["sort"] = args.sort

    other_options = {
        "having": having,
        "id": getattr(args, "id", False),
        "konsole": getattr(args, "konsole", False),
        "null": getattr(args, "null", False),
        "limit": args.limit if paginate_after_filter and args.limit is not None
        else 99999999999,
        "offset": args.offset if paginate_after_filter and args.offset is not None
        else 0,
        "subquery": None,
        "subquery_indent": getattr(args, "subquery_indent", None) or "",
        "subquery_having": None,
        "sort": args.sort,
        "type": None,
        "verbose": getattr(args, "verbose", False),
    }
    if subqueries:
        other_options["subqueries"] = subqueries
    return query_text, main_options, other_options


def main() -> None:
    """Main entry point for the CLI tool."""
    parser = argparse.ArgumentParser(
        description=i18nc("@info:shell", "An improved search tool for Baloo")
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
    parser.add_argument("-n", "--subquery-indent", help=i18nc("@info:shell", "subquery results indent character"))
    parser.add_argument("-s", "--sort", help=i18nc("@info:shell", "sorting criteria <auto|none>"))
    parser.add_argument("-t", "--type", help=i18nc("@info:shell", "type of Baloo data to be searched"))
    parser.add_argument("-v", "--verbose", action="store_true", help=i18nc("@info:shell", "Verbose mode"))
    parser.add_argument("--no-aliases", action="store_true",
                        help=i18nc("@info:shell", "search the tags and names as written, without their aliases"))

    parser.add_argument("--day", type=int, help=i18nc("@info:shell", "filter by the day of modification, --month is required"))
    parser.add_argument("--month", type=int, help=i18nc("@info:shell", "filter by the month of modification, --year is required"))
    parser.add_argument("--year", type=int, help=i18nc("@info:shell", "filter by the year of modification"))

    parser.add_argument("--help-query", action="store_true", help=i18nc("@info:shell", "show query syntax help"))
    parser.add_argument("--version", action="store_true", help=i18nc("@info:shell", "show version information"))

    args, unknown_args = parse_search_arguments(parser)

    if args.version:
        print_version()
        return

    if args.help_query:
        print_help_query()
        return

    query_text, main_options, other_options = build_search_request(parser, args, unknown_args)
    if not query_text and not other_options.get("subqueries") and not args.type and not args.directory:
        parser.print_help()
        return

    # Configuration and Sort restoring
    user_config = load_config()
    # if args.sort:
    #     if user_config.get("last_sort_order") != args.sort:
    #         user_config["last_sort_order"] = args.sort
    #         save_config(user_config)
    # elif "last_sort_order" in user_config:
    #     args.sort = user_config["last_sort_order"]

    # Tags and people are found by any of their names (see alias_tools and
    # entity_tools). The names harvest is read only for a query with person
    # terms.
    from ..tools.alias_tools import expand_tag_aliases, load_alias_index
    from ..tools.entity_tools import (
        expand_entity_terms, load_entity_index, load_harvest_catalog,
        mentions_entities)
    start_time = time.time()
    alias_index = entity_index = entity_catalog = None
    if not args.no_aliases:
        alias_index = load_alias_index()
        entity_index = load_entity_index(alias_index=alias_index)
        entity_catalog = functools.partial(load_harvest_catalog, entity_index)

    if other_options["verbose"]:
        print(i18nc("@info:shell", "Query: '%1'", query_text))
        expanded_query = query_text
        if mentions_entities(query_text):
            if callable(entity_catalog):
                # Read once, for the searcher too.
                entity_catalog = entity_catalog()
            expanded_query = expand_entity_terms(
                query_text, entity_index, entity_catalog)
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

        # Pre-cache constant flags and formatting strings for the loop
        show_id = other_options["id"]
        use_konsole = other_options["konsole"]
        id_fmt = i18nc("@info:shell %1 is the Baloo document ID", " [ID: %1]")
        # With --null the reader is another program (xargs -0, the Dolphin
        # search): each result goes to it at once, even through a pipe.
        end = "\0" if other_options["null"] else "\n"
        flush = other_options["null"]
        write = sys.stdout.write

        # Consume the library generator
        for item in searcher.search(query_text, main_options, other_options):
            path = item["path"]
            output = f"file:/'{path}'" if use_konsole else path
            if show_id:
                output = f"{output}{id_fmt.replace('%1', str(item['id']))}"

            write(f"{output}{end}")
            if flush:
                sys.stdout.flush()
            files_count += 1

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
        sys.exit(0)
    except BrokenPipeError:
        # Silence errors when used with 'head' or 'less' and the pipe is closed
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        sys.exit(1)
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
            sys.exit(0)
        except SystemExit:
            os._exit(0)
    except Exception as e:
        print(i18nc("@info:shell", "Critical error: %1", e), file=sys.stderr)
        sys.exit(1)
