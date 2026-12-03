"""
Bagheera Search Library
A Python interface for the Baloo search wrapper.
"""

import ctypes
import itertools
import json
import logging
import os
import re
import sys
import threading
from os import stat as stat_path
from pathlib import Path
from stat import S_ISDIR
from typing import Dict, Any, Iterator, Optional, Union

from ...tools.alias_tools import expand_tag_aliases
from ...tools.baloo_tools import (
    BalooTools, get_dates, get_info, get_mime_type, get_xattr_terms)
from ..query_parser_lib import parse_date

from pyparsing import (
    pyparsing_unicode, one_of, infix_notation, Group, OneOrMore, opAssoc,
    ParserElement, QuotedString, Word, Optional as pyOptional, Forward,
    Suppress
)

ParserElement.enable_packrat()

logger = logging.getLogger(__name__)
_baloo_wrapper_lock = threading.Lock()


PROP_ANALYSIS_PATTERN = re.compile(
    r"\"[^\"]*\"|'[^']*'|\b(\w+)[ \t]*(?:==|!=|!:|>=|<=|=|>|<|:)",
    re.IGNORECASE
)


def with_alias_tags(tags: list, alias_index) -> list:
    """Add to the tags of a file the aliases of those tags.

    The aliases of a level apply to its subtags (see
    AliasIndex.inherited_aliases): a file tagged "Travel/Xapón/Kyoto" gets
    the aliases of "Travel/Xapón", as Baloo finds it by ``tags="Travel/Xapón"``.
    The aliases are expanded like the tags themselves (every word, and
    without accents; see BalooTools._expand_tags), so HAVING clauses compare
    them as if the file had them as tags.

    Args:
        tags: The expanded tags of a file (see BalooTools.get_xattr_terms).
        alias_index: The aliases (see alias_tools.AliasIndex), or None.

    Returns:
        The tags plus the alias terms.
    """
    if not tags or not alias_index:
        return tags
    aliases = [alias for tag in tags for alias in alias_index.inherited_aliases(tag)]
    if not aliases:
        return tags
    return sorted(set(tags) | set(BalooTools._expand_tags(aliases)))


def analyze_query_properties(text: str) -> dict:
    """
    Analyzes a query string and classifies properties, correctly handling
    quoted values while identifying the property name preceding them.

    Categories:
    - dates: created, modified
    - mimetype: mimetype, type
    - property: any other property followed by an operator
    - xattr: rating, tags, usercomment
    """
    results = {
        "dates": 0,
        "mimetype": 0,
        "property": 0,
        "xattr": 0,
    }

    # Created is not supported by Baloo, but we can still recognize it as a date property.
    date_keywords = {"created", "modified"}
    mimetype_keywords = {"type", "mimetype"}
    xattr_keywords = {"tags", "rating", "usercomment"}

    # finditer allows us to process matches one by one
    for match in PROP_ANALYSIS_PATTERN.finditer(text):
        # group(1) will only be present if the third part of the regex (the
        # property) matched
        prop_name = match.group(1)

        if prop_name:
            prop_lower = prop_name.lower()

            if prop_lower in xattr_keywords:
                results["xattr"] += 1
            elif prop_lower in date_keywords:
                results["dates"] += 1
            elif prop_lower in mimetype_keywords:
                results["mimetype"] += 1
            else:
                results["property"] += 1

    return results


class EvaluateExpression:
    """
    A class to parse and evaluate complex search expressions.

    Features:
    - Logical operators (AND, OR, NOT).
    - Comparison operators (==, =, !=, !:, :, >, <, >=, <=).
    - True recursive implicit AND logic (handles 'a (b c)' and '(a b)').
    - Empty value handling (property: matches non-existence).
    """

    def __init__(self):
        """Initializes the evaluator and builds the grammar."""
        self.grammar = self._build_grammar()

    def _is_empty(self, value):
        """Checks if a value is None, an empty string, or an empty list."""
        if value is None:
            return True
        if isinstance(value, (str, list)) and len(value) == 0:
            return True
        return False

    def _compare_single(self, l_val, op, r_val):
        """Performs comparison between two values based on the operator."""
        r_is_empty_query = not r_val or (
            isinstance(r_val, str) and not r_val.strip()
        )

        if r_is_empty_query:
            l_is_empty = self._is_empty(l_val)
            if op in ("=", ":", "=="):
                return l_is_empty
            if op in ("!=", "!:"):
                return not l_is_empty
            return False

        # A missing property only satisfies negative operators; otherwise
        # str(None) == "none" would match e.g. `author:one` or `width>0`.
        if l_val is None:
            return op in ("!=", "!:")

        if op == "==":
            return str(l_val) == str(r_val)

        # Try numeric comparison for >, <, >=, <=
        if op in (">", "<", ">=", "<="):
            try:
                curr_l = l_val if isinstance(l_val, (int, float)) else float(l_val)
                curr_r = r_val if isinstance(r_val, (int, float)) else float(r_val)
                if op == ">":
                    return curr_l > curr_r
                if op == "<":
                    return curr_l < curr_r
                if op == ">=":
                    return curr_l >= curr_r
                if op == "<=":
                    return curr_l <= curr_r
            except (ValueError, TypeError):
                # Fallback to string comparison if not numeric
                pass

        # Normalize to lowercase strings for text comparison
        curr_l = str(l_val).lower()
        curr_r = str(r_val).lower()

        if op == "=":
            return curr_l == curr_r
        if op == ":":
            return curr_r in curr_l
        if op == "!=":
            return curr_l != curr_r
        if op == "!:":
            return curr_r not in curr_l
        if op == ">":
            return curr_l > curr_r
        if op == "<":
            return curr_l < curr_r
        if op == ">=":
            return curr_l >= curr_r
        if op == "<=":
            return curr_l <= curr_r

        return False

    def _compare(self, data, left_key, op, right_val):
        """Resolves data keys and handles list-type values."""
        l_val = data.get(left_key)

        r_key_lookup = str(right_val).lower()
        if r_key_lookup in data:
            r_val = data[r_key_lookup]
        else:
            r_val = right_val

        if isinstance(l_val, list):
            if not l_val:
                return self._compare_single(None, op, r_val)
            # Pre-compute r_val_lower once outside the any() loop
            # r_val_lower = str(r_val).lower() if isinstance(r_val, str) else r_val
            return any(
                # self._compare_single(item, op, r_val_lower)
                self._compare_single(item, op, r_val)
                for item in l_val
            )

        return self._compare_single(l_val, op, r_val)

    def _create_evaluator_func(self, tokens):
        """Creates a lambda function for a parsed condition block."""
        t = tokens[0]
        if len(t) == 1:
            # Pre-lowercase the search term once during compilation
            search_term_lower = str(t[0]).lower()
            return lambda data: self._compare_single(data.get('path'), ':', search_term_lower)

        # Pre-lower the key during compilation to save time in the loop
        l_key = t[0].lower()
        op = t[1]
        r_val = t[2] if len(t) > 2 else ""
        return lambda data: self._compare(data, l_key, op, r_val)

    def _build_grammar(self):
        """
        Constructs a grammar where parentheses always contain
        an Implicit AND sequence of expressions.
        """
        operators = one_of(["==", ">=", "<=", "!=", "!:", "=", ">", "<", ":"])
        # Unicode letters too, so `tags=ñandú` or `album:Música` parse.
        identifier = Word(pyparsing_unicode.alphanums + "_./\\-")
        quoted_string = QuotedString("'") | QuotedString('"')
        operand = quoted_string | identifier

        condition = Group(
            (operand + operators + pyOptional(operand)) |
            operand
        )
        condition.set_parse_action(self._create_evaluator_func)

        # Forward declaration for the full recursive sequence
        full_expr_seq = Forward()

        # Handle implicit AND (sequence of expressions)
        def handle_implicit_and(t):
            items = t.as_list()
            if len(items) == 1:
                return items[0]
            return lambda data: all(f(data) for f in items if callable(f))

        # Manually define parentheses to wrap the full sequence
        lpar = Suppress("(")
        rpar = Suppress(")")

        # Parenthesized expression contains a sequence
        parens = lpar + full_expr_seq + rpar

        # Infix notation handles NOT, AND, OR
        # We include 'parens' as a primary atom alongside 'condition'
        atom = parens | condition

        logical_expr = infix_notation(
            atom,
            [
                ("NOT", 1, opAssoc.RIGHT, lambda t: (
                    lambda d: not t[0][1](d))),
                ("AND", 2, opAssoc.LEFT, lambda d_l: (
                    lambda d: all(f(d) for f in d_l[0] if callable(f)))),
                ("OR", 2, opAssoc.LEFT, lambda d_l: (
                    lambda d: any(f(d) for f in d_l[0] if callable(f)))),
            ]
        )

        # Define the sequence: a sequence is one or more logical expressions
        full_expr_seq <<= OneOrMore(logical_expr).set_parse_action(
            handle_implicit_and)

        return full_expr_seq

    def compile(self, expression):
        """Compiles a query string into a callable function."""
        if not expression or not expression.strip():
            return lambda data: True

        try:
            parsed = self.grammar.parse_string(expression, parse_all=True)
            return parsed[0]
        except Exception as e:
            print(f"Syntax error on expression: {e}")
            return lambda data: False


# Module-level cached evaluator to avoid reconstructing pyparsing grammar
# on every search call.
_evaluator: EvaluateExpression = None


def _get_evaluator() -> EvaluateExpression:
    """Lazily creates and caches the EvaluateExpression singleton."""
    global _evaluator
    if _evaluator is None:
        _evaluator = EvaluateExpression()
    return _evaluator


class BagheeraSearcher:
    """Class to handle Baloo searches and interact with the C wrapper.

    With an alias index, a tag is found by any of its names: tags terms
    whose value is an alias also look for the tags with that alias (see
    expand_tag_aliases), and HAVING clauses see the aliases of the tags of
    each file (see with_alias_tags).
    """

    def __init__(self, lib_path: Optional[Union[str, Path]] = None,
                 alias_index=None) -> None:
        """Load the Baloo wrapper.

        Args:
            lib_path: Path of the wrapper library; searched for when None.
            alias_index: The aliases (see alias_tools.AliasIndex and
                load_alias_index), or None to search the tags as written.
        """
        self.ids_processed: set[int] = set()
        self.alias_index = alias_index
        self.baloo_lib = self._load_baloo_wrapper(lib_path)

    def _load_baloo_wrapper(self, custom_path: Optional[Union[str, Path]]) \
            -> ctypes.CDLL:
        """Loads and configures the Baloo C wrapper library."""
        if custom_path:
            lib_path = Path(custom_path)
        else:
            lib_name = "libbaloo_wrapper.so"
            if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
                base_dir = Path(getattr(sys, '_MEIPASS')) / 'lib'
            else:
                base_dir = Path(__file__).parent.absolute()

            search_paths = [base_dir]

            if sys.prefix != sys.base_prefix:
                venv_base = Path(sys.prefix)
                search_paths.append(venv_base / "lib64")
                search_paths.append(venv_base / "lib")

            search_paths.extend([
                Path("/lib64"),
                Path("/lib"),
                Path("/usr/lib64"),
                Path("/usr/lib"),
                Path("/usr/local/lib64"),
                Path("/usr/local/lib")
            ])

            lib_path = None
            for path in search_paths:
                potential_path = path / lib_name
                if potential_path.exists():
                    lib_path = potential_path
                    break

        if lib_path is None or not lib_path.exists():
            raise FileNotFoundError(
                f"ERROR: Baloo wrapper '{lib_name}' not found at "
                f"{search_paths}"
            )

        lib = ctypes.CDLL(str(lib_path))
        lib.execute_baloo_query.argtypes = [ctypes.c_char_p]
        lib.execute_baloo_query.restype = ctypes.c_char_p
        lib.get_file_properties.argtypes = [ctypes.c_char_p]
        lib.get_file_properties.restype = ctypes.c_char_p

        return lib

    def get_baloo_info(self, file_path: str) -> Dict[str, str]:
        """Extract properties for a specific file directly from file."""
        with _baloo_wrapper_lock:
            result = self.baloo_lib.get_file_properties(file_path.encode("utf-8"))
        if not result:
            return {}

        data_raw = result.decode("utf-8")
        properties = {}
        for entry in data_raw.split("|"):
            if ":" in entry:
                k, v = entry.split(":", 1)
                properties[k] = v

        return properties

    def _execute_query(self, options: Dict[str, Any]) -> list:
        """Helper method to execute the query against the C wrapper."""
        query_json = json.dumps(options).encode("utf-8")
        with _baloo_wrapper_lock:
            result_ptr = self.baloo_lib.execute_baloo_query(query_json)

        if result_ptr is None:
            raise RuntimeError("Baloo wrapper returned no query response")

        try:
            raw_results = result_ptr.decode("utf-8")
            results = json.loads(raw_results)
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            raise RuntimeError("Baloo wrapper returned an invalid query response") from e
        if not isinstance(results, list):
            raise RuntimeError("Baloo wrapper returned a non-list query response")
        return results

    def _get_item_info(self, item, file_id, needs: dict) -> dict:
        """
        Optimized helper to build the file metadata dictionary.
        It populates keys in lowercase directly to avoid redundant loops.
        """
        file_path = item["path"]  # Access item["path"] once
        info = {
            'path': file_path,
            'filename': os.path.basename(file_path),
            'type': "unknown"
        }
        # Using dict updates with comprehensions is faster than manual loops
        if needs['property']:
            info.update({k.lower(): v for k, v in get_info(file_id).items()})
        if needs['xattr']:
            terms = get_xattr_terms(file_id)
            if self.alias_index and terms.get('tags'):
                terms['tags'] = with_alias_tags(terms['tags'], self.alias_index)
            info.update({k.lower(): v for k, v in terms.items()})
        if needs['mimetype']:
            info.update({k.lower(): v for k, v in get_mime_type(file_id).items()})
        if needs['dates']:
            info.update({k.lower(): v for k, v in get_dates(file_id).items()})
        return info

    def search_subquery(
        self,
        query_text: str,
        options: Dict[str, Any],
        search_opts: Dict[str, Any],
        files_count: int,
        having_evaluator: Any,
        having_sources: Dict[str, bool]
    ) -> Iterator[Dict[str, Any]]:
        """Executes a subquery search yielded item by item."""
        options["query"] = query_text
        files = self._execute_query(options)

        # Pre-calculate source requirements
        needs = {k: v > 0 for k, v in having_sources.items()}

        for item in files:
            if search_opts.get("limit", 0) <= 0:
                break

            file_id = int(item["id"], 16)
            if file_id in self.ids_processed:
                continue

            self.ids_processed.add(file_id)

            if having_evaluator:
                file_info = self._get_item_info(item, file_id, needs)
            else:
                file_info = None

            if not file_info or having_evaluator(file_info):
                if files_count >= search_opts.get("offset", 0):
                    search_opts["limit"] -= 1
                    yield item
                files_count += 1

    def parse_properties(self, query_text: str) -> str:
        """
        Parses the query text to identify and handle properties.
        Returns a modified query string suitable for Baloo.

        Every query sent to Baloo goes through here (main query, folders and
        subqueries). Tags terms that name an alias also look for the tags
        with that alias (see expand_tag_aliases).
        """
        # # Define operators, ordered with multi-character operators first to prevent partial matches
        # operators = r">=|<=|!=|!:|=|>|<|:"

        # # Build the pattern using lookahead to verify the operator follows 'comment'
        # pattern = rf'\bcomment\b(?=\s*(?:{operators}))'

        # query_text = re.sub(pattern, 'UserComment', query_text)

        return expand_tag_aliases(query_text, self.alias_index)

    def search_combined(
        self,
        query_text: str,
        main_options: Dict[str, Any],
        search_opts: Dict[str, Any],
    ) -> Iterator[Dict[str, Any]]:
        """Combine subquery results from folders selected by the main query."""
        options = dict(main_options)
        options.pop("limit", None)
        options.pop("offset", None)
        items: Dict[int, Dict[str, Any]] = {}
        evaluator = _get_evaluator()

        def filter_results(files: list, having: Optional[str]) -> Iterator[Dict[str, Any]]:
            predicate = None
            needs = {}
            if having:
                expression = parse_date(having)
                predicate = evaluator.compile(expression)
                needs = {k: v > 0 for k, v in analyze_query_properties(expression).items()}
            for item in files:
                file_id = int(item["id"], 16)
                if not predicate or predicate(self._get_item_info(item, file_id, needs)):
                    yield item

        folder_options = dict(options)
        for date_filter in ("year", "month", "day"):
            folder_options.pop(date_filter, None)
        folder_options["type"] = "folder"
        folder_options["query"] = self.parse_properties(parse_date(query_text))
        folders = list(filter_results(self._execute_query(folder_options), search_opts["having"]))
        if not folders:
            return

        def result_set(query: str, having: Optional[str]) -> set:
            query_options = dict(options)
            query_options["query"] = self.parse_properties(parse_date(query))
            result = set()
            for folder in folders:
                query_options["directory"] = folder["path"]
                files = self._execute_query(query_options)
                if options.get("type") and options["type"].lower() != "folder":
                    filtered = []
                    for item in files:
                        try:
                            if not S_ISDIR(stat_path(item["path"]).st_mode):
                                filtered.append(item)
                        except FileNotFoundError:
                            logger.debug("Indexed file no longer exists: %s", item["path"])
                    files = filtered
                for item in filter_results(files, having):
                    file_id = int(item["id"], 16)
                    items.setdefault(file_id, item)
                    result.add(file_id)
            return result

        results = []
        operators = []
        needs_universe = False
        first_operator = None
        for index, (operator, query, having) in enumerate(search_opts["subqueries"]):
            if operator not in ("AND", "AND NOT", "OR", "OR NOT", "OR EXCLUSIVE", "NOT"):
                raise ValueError(f"Unknown subquery operator: {operator}")
            if index == 0:
                first_operator = operator
            else:
                if operator == "NOT":
                    operator = "AND NOT"
                operators.append(operator)
            results.append(result_set(query, having))
            needs_universe = needs_universe or operator == "OR NOT" or (
                index == 0 and operator in ("NOT", "AND NOT"))

        universe = result_set("", None) if needs_universe else set()
        if first_operator in ("NOT", "AND NOT", "OR NOT"):
            results[0] = universe - results[0]
        for i, operator in enumerate(operators):
            if operator == "OR NOT":
                results[i + 1] = universe - results[i + 1]
                operators[i] = "OR"

        for level in ("AND", "OR EXCLUSIVE", "OR"):
            i = 0
            while i < len(operators):
                operator = operators[i]
                if operator != level and not (level == "AND" and operator == "AND NOT"):
                    i += 1
                    continue
                if operator == "AND NOT":
                    combined = results[i] - results[i + 1]
                elif level == "AND":
                    combined = results[i] & results[i + 1]
                elif level == "OR EXCLUSIVE":
                    combined = results[i] ^ results[i + 1]
                else:
                    combined = results[i] | results[i + 1]
                results[i:i + 2] = [combined]
                operators.pop(i)

        selected = (
            (file_id, item) for file_id, item in items.items()
            if file_id in results[0] and file_id not in self.ids_processed
        )
        offset = search_opts.get("offset", 0)
        limit = search_opts.get("limit", 99999999999)
        for file_id, item in itertools.islice(selected, offset, offset + limit):
            self.ids_processed.add(file_id)
            yield item

    def search(
        self,
        query_text: str,
        main_options: Dict[str, Any],
        search_opts: Dict[str, Any],
    ) -> Iterator[Dict[str, Any]]:
        """
        Main search generator. Yields file dictionaries.
        """
        if search_opts.get("subqueries"):
            yield from self.search_combined(query_text, main_options, search_opts)
            return

        ee = _get_evaluator()

        if search_opts['having']:
            having = parse_date(search_opts['having'])
            having_evaluator = ee.compile(having)
            having_sources = analyze_query_properties(having)
        else:
            having_sources = {}
            having_evaluator = None

        if search_opts['subquery_having']:
            having = parse_date(search_opts['subquery_having'])
            subquery_having_evaluator = ee.compile(having)
            subquery_having_sources = analyze_query_properties(having)
        else:
            subquery_having_sources = {}
            subquery_having_evaluator = None

        # Pre-calculate source requirements for the main 'having'
        needs = {k: v > 0 for k, v in having_sources.items()}

        # Make a copy to avoid mutating the caller's dict
        options = dict(main_options)
        options["query"] = self.parse_properties(parse_date(query_text))
        is_subquery = search_opts.get("subquery") is not None
        main_query_options = options
        if is_subquery:
            main_query_options = dict(options)
            for date_filter in ("year", "month", "day"):
                main_query_options.pop(date_filter, None)
        files = self._execute_query(main_query_options)

        if not files:
            return

        if is_subquery:
            if search_opts.get("type"):
                options["type"] = search_opts["type"]
            elif "type" in options:
                options.pop("type")

            rec_query = self.parse_properties(search_opts.get("subquery"))
            query_text = parse_date(rec_query) if rec_query else ""

        files_count = 0
        for item in files:
            if search_opts.get("limit", 0) <= 0:
                break

            file_id = int(item["id"], 16)
            if file_id in self.ids_processed:
                continue

            self.ids_processed.add(file_id)

            if having_evaluator:
                file_info = self._get_item_info(item, file_id, needs)
            else:
                file_info = None

            if not file_info or having_evaluator(file_info):
                if is_subquery:
                    options["directory"] = item["path"]
                    yield from self.search_subquery(
                        query_text, options, search_opts, files_count,
                        subquery_having_evaluator, subquery_having_sources
                    )
                else:
                    # limit/offset are applied here (after HAVING) when the
                    # caller kept them out of the Baloo query options.
                    if files_count >= search_opts.get("offset", 0):
                        search_opts["limit"] = search_opts.get("limit", 0) - 1
                        yield item
                    files_count += 1

    def reset_state(self) -> None:
        """Clears the processed IDs to allow for fresh consecutive searches."""
        self.ids_processed.clear()


if __name__ == "__main__":
    # Integration test block
    print(f"Testing {__file__} integration:")
    try:
        searcher = BagheeraSearcher()
        print("✔ Library and wrapper loaded successfully.")

        # Test search (limited to 1 result for today)
        test_main_opts = {"limit": 1}
        test_search_opts = {"limit": 1}

        print("Searching for recent files...")
        results = list(searcher.search(
            "MODIFIED TODAY", test_main_opts, test_search_opts
        ))

        if results:
            print(f"✔ Found: {results[0].get('path')}")
        else:
            print("? No files found for today, but search executed correctly.")

    except FileNotFoundError as e:
        print(f"✘ Setup error: {e}")
    except Exception as e:
        print(f"✘ Unexpected error: {e}")
