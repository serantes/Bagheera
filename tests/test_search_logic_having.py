"""The logic of HAVING expressions, checked against a reference model.

The reference model below is written from the documented rules (see the
HAVING section of help_texts.py), independently of the evaluator in
search.py, and kept as plain as possible. Every combination of operator,
type of value and logical structure is checked against it, so a change of
the evaluator that changes a result fails here.

The documented rules:
- Text comparisons ignore case and accents, as Baloo does, except '=='.
- An empty value ("") checks for a value: '=', ':' and '==' hold when the
  file has no value (no property, an empty text or an empty list), '!='
  and '!:' when it has one; other operators never hold.
- A file without a property only matches '!=' and '!:' with a value.
- With a list of values (tags), the positive operators hold when one item
  matches and '!=' and '!:' when every item does (no item matches the
  positive form).
- '=', '!=', '>', '<', '>=' and '<=' compare numbers when both values are
  numbers (or texts of numbers: "05" is 5), and the texts otherwise. '=='
  compares the exact texts.
- ':' and '!:' look for a text in a text, but a number is not found by its
  digits: 1 is not in 10. As in Baloo, one with decimals is also found by how
  it starts, with three characters at least.
- A quoted value is always a text. An unquoted value that names a property
  of the file is compared with that property; unquoted numbers and dates
  are always values.
- A word without an operator is looked for in the path of the file.
- NOT binds tightest, then AND, then OR; conditions one after the other
  are joined with AND, with the same precedence as a written AND.
  Operators of the same level go left to right. AND, OR and NOT are only
  operators in uppercase, and in uppercase they are never values or words.
"""

import datetime
import itertools
import random
import re
import unicodedata

import pytest

from bagheerasearch.core.search_lib.search import (
    BagheeraSearcher, EvaluateExpression, _AnyOf, _baloo_terms, _having_filter)
from bagheerasearch.tools.baloo_tools.baloo_tools import (
    BalooTools, normalize_text)


# --- Reference model ------------------------------------------------------

NEGATIVE = ("!=", "!:")
ORDER = {">": lambda a, b: a > b, "<": lambda a, b: a < b,
         ">=": lambda a, b: a >= b, "<=": lambda a, b: a <= b}
NUMBER = re.compile(r"\d+")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def is_empty(value):
    return value is None or value == "" or value == []


def is_empty_right(value):
    return is_empty(value) or (isinstance(value, str) and not value.strip())


def as_number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str) and re.fullmatch(
            r"\s*[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?\s*", value):
        return float(value)
    return None


def plain(value):
    """A text without case nor accents, whatever way they are written."""
    return "".join(char for char in unicodedata.normalize("NFKD", str(value))
                   if not unicodedata.combining(char)).lower()


def contains(left, right):
    if as_number(right) is not None and isinstance(left, (int, float)):
        text = str(right).strip()
        return left == as_number(right) or isinstance(left, float) and \
            len(text) >= 3 and str(left).startswith(text)
    return plain(right) in plain(left)


def compare_one(left, op, right):
    """One value of a file (never a list) against one right value."""
    if left is None:
        return op in NEGATIVE
    if op == "==":
        return str(left) == str(right)
    left_number, right_number = as_number(left), as_number(right)
    numbers = left_number is not None and right_number is not None
    if op in ORDER:
        if numbers:
            return ORDER[op](left_number, right_number)
        return ORDER[op](plain(left), plain(right))
    if numbers and op in ("=", "!="):
        return (left_number == right_number) is (op == "=")
    return {"=": plain(left) == plain(right),
            "!=": plain(left) != plain(right),
            ":": contains(left, right),
            "!:": not contains(left, right)}[op]


def compare(left, op, right):
    """A property of a file (maybe a list) against a right value."""
    if is_empty_right(right):
        if op in ("=", ":", "=="):
            return is_empty(left)
        if op in NEGATIVE:
            return not is_empty(left)
        return False
    if isinstance(left, list):
        if not left:
            return compare_one(None, op, right)
        if op in NEGATIVE:
            return all(compare_one(item, op, right) for item in left)
        return any(compare_one(item, op, right) for item in left)
    return compare_one(left, op, right)


def model_condition(key, op, value, quoted, data):
    """The documented result of the condition ``key op value``."""
    right = value
    if not quoted and value and not NUMBER.fullmatch(value) \
            and not DATE.fullmatch(value) and value.lower() in data:
        right = data[value.lower()]
    return compare(data.get(key.lower()), op, right)


def model_word(word, data):
    return plain(word) in plain(data.get("path", ""))


# --- Values ---------------------------------------------------------------

OPERATORS = ["=", "==", ":", "!=", "!:", ">", ">=", "<", "<="]

# Values of a property of a file, of every type the index gives.
LEFT_VALUES = [
    "missing", None, "", "abc", "ABC", "Abd", "Música", "musica", "10",
    "Mu\u0301sica", 29.97, 2.8,
    "9", "007", "7", 0, 0.0, "0", 5, 10, 1920, 1.5, 10.0, -3, " 12 ", "nan",
    "inf", "1e3", "2024-03-15", "2024-03-16",
    [], ["abc"], ["ABC", "xyz"], ["abc", "abd"], ["10", "9"], ["a b"],
]

# Right values as written in the expression: (text, quoted).
RIGHT_VALUES = [
    ("abc", False), ("ABC", False), ("abd", False), ("ab", False),
    ("Música", False), ("musica", False), ("10", False), ("9", False),
    ("29.9", False), ("2.8", False), ("29", False), ("1", False),
    ("007", False), ("7", False), ("0", False), ("5", False),
    ("1.5", False), ("10.0", False), ("1e3", False), ("-3", False),
    ("nan", False),
    ("2024-03-15", False), ("2024-03", False),
    ("", True), ("abc", True), ("10", True), ("a b", True), ("x-y", False),
]


def render(key, op, value, quoted):
    if quoted:
        return f'{key}{op}"{value}"'
    return f"{key}{op}{value}"


def file_with(value):
    return {} if value == "missing" else {"prop": value}


@pytest.fixture(scope="module")
def evaluator():
    return EvaluateExpression()


# --- Every operator with every type of value ------------------------------

@pytest.mark.parametrize("op", OPERATORS)
@pytest.mark.parametrize("right", RIGHT_VALUES, ids=repr)
def test_every_operator_with_every_type_of_value(evaluator, op, right):
    value, quoted = right
    predicate = evaluator.compile(render("prop", op, value, quoted), strict=True)
    for left in LEFT_VALUES:
        data = file_with(left)
        expected = model_condition("prop", op, value, quoted, data)
        assert predicate(data) is expected, (render("prop", op, value, quoted), left)


@pytest.mark.parametrize("op", OPERATORS)
def test_property_names_and_values_ignore_case(evaluator, op):
    for left in LEFT_VALUES:
        data = file_with(left)
        expected = model_condition("prop", op, "abc", False, data)
        assert evaluator.compile(f"PROP{op}abc")(data) is expected
        assert evaluator.compile(f"Prop {op} abc")(data) is expected


@pytest.mark.parametrize("op", OPERATORS)
def test_comparing_two_properties(evaluator, op):
    expression = f"prop{op}other"
    predicate = evaluator.compile(expression, strict=True)
    for left, right in itertools.product(LEFT_VALUES, LEFT_VALUES):
        if isinstance(right, list):
            continue  # A list on the right is not a documented comparison.
        data = file_with(left)
        if right != "missing":
            data["other"] = right
        expected = model_condition("prop", op, "other", False, data)
        assert predicate(data) is expected, (expression, left, right)


@pytest.mark.parametrize("op", OPERATORS)
def test_quoted_names_numbers_and_dates_are_values(evaluator, op):
    data = {"prop": 10, "other": 3, "10": 1, "2024-03-15": 99}
    for value, quoted in [("other", True), ("10", False), ("2024-03-15", False)]:
        expected = compare(10, op, value)
        assert evaluator.compile(render("prop", op, value, quoted))(data) is expected


def test_words_without_operator_are_looked_for_in_the_path(evaluator):
    data = {"path": "/Photos/Holiday-2024/Cafe\u0301/IMG_1.jpg", "holiday": "no"}
    for word in ["holiday", "HOLIDAY", "img_1", "2024", "photos/holiday",
                 "missing", "jpg", "x", "café", "cafe", "cafè/img"]:
        assert evaluator.compile(word)(data) is model_word(word, data)


# --- Logical structure ----------------------------------------------------

# Conditions of the random expressions: (key, op, value, quoted).
CONDITIONS = [
    ("rating", ">=", "3", False), ("rating", "=", "", True),
    ("rating", "!=", "5", False), ("rating", "<", "2", False),
    ("width", ">", "height", False), ("width", ">=", "1920", False),
    ("height", "<=", "1080", False), ("aspectratio", ">", "1.5", False),
    ("tags", "=", "travel", False), ("tags", "!=", "work", False),
    ("tags", ":", "fam", False), ("tags", "!:", "tmp", False),
    ("tags", "=", "", True), ("tags", "!=", "", True),
    ("title", "=", "Sunset", False), ("title", "==", "Sunset", False),
    ("title", ":", "sun", False), ("title", "!:", "sun", True),
    ("modified", ">=", "2024-01-01", False),
    ("modified", "<", "2024-06-01", False),
    ("usercomment", ":", "beach", False),
]
WORDS = ["img", "png", "trip"]


def random_file(rng):
    data = {"path": rng.choice(["/a/img1.jpg", "/b/trip/IMG2.png", "/c/x.gif"])}
    if rng.random() < 0.8:
        data["rating"] = rng.randint(0, 5)
    if rng.random() < 0.8:
        data["width"] = rng.choice([800, 1080, 1920, 4000])
    if rng.random() < 0.8:
        data["height"] = rng.choice([600, 1080, 1920, 3000])
    if rng.random() < 0.5:
        data["aspectratio"] = rng.choice([1.0, 1.5, 1.78])
    if rng.random() < 0.8:
        data["tags"] = rng.sample(["travel", "work", "family", "tmp", "fam"],
                                  rng.randint(0, 3))
    if rng.random() < 0.7:
        data["title"] = rng.choice(["Sunset", "sunset", "SUNSET over sea", ""])
    if rng.random() < 0.8:
        data["modified"] = rng.choice(["2023-12-31", "2024-01-01",
                                       "2024-05-31", "2024-06-01"])
    if rng.random() < 0.3:
        data["usercomment"] = rng.sample(["beach", "beaches", "city"], 2)
    return data


def random_expression(rng, depth):
    """Return (text, function of the data) of a random expression.

    Subexpressions are always in parentheses: what this checks is that
    the operators combine the right results, whatever their precedence
    (see the precedence tests below).
    """
    if depth == 0 or rng.random() < 0.3:
        if rng.random() < 0.15:
            word = rng.choice(WORDS)
            return word, lambda data: model_word(word, data)
        key, op, value, quoted = rng.choice(CONDITIONS)
        return (render(key, op, value, quoted),
                lambda data: model_condition(key, op, value, quoted, data))
    kind = rng.choice(["NOT", "AND", "OR", "implicit"])
    left_text, left = random_expression(rng, depth - 1)
    if kind == "NOT":
        return f"NOT ({left_text})", lambda data: not left(data)
    right_text, right = random_expression(rng, depth - 1)
    if kind == "OR":
        return (f"({left_text}) OR ({right_text})",
                lambda data: left(data) or right(data))
    joiner = " AND " if kind == "AND" else " "
    return (f"({left_text}){joiner}({right_text})",
            lambda data: left(data) and right(data))


def test_random_expressions_follow_the_model():
    rng = random.Random(20261206)
    files = [random_file(rng) for _ in range(60)]
    evaluator = EvaluateExpression()
    for _ in range(300):
        text, expected = random_expression(rng, 3)
        predicate = evaluator.compile(text, strict=True)
        for data in files:
            assert predicate(data) is expected(data), (text, data)


@pytest.mark.parametrize("a, b, c", list(itertools.product([False, True], repeat=3)))
def test_operator_precedence(evaluator, a, b, c):
    """NOT binds tightest, then AND, then OR; a sequence of conditions is
    an AND. Operators of the same level are taken left to right."""
    data = {"a": "1" if a else "0", "b": "1" if b else "0", "c": "1" if c else "0"}
    cases = {
        "a=1 AND b=1 OR c=1": (a and b) or c,
        "a=1 OR b=1 AND c=1": a or (b and c),
        "NOT a=1 AND b=1": (not a) and b,
        "NOT a=1 OR b=1": (not a) or b,
        "NOT (a=1 OR b=1)": not (a or b),
        "NOT NOT a=1": a,
        "a=1 OR b=1 OR c=1": a or b or c,
        "a=1 AND b=1 AND c=1": a and b and c,
        "(a=1 OR b=1) AND c=1": (a or b) and c,
        "a=1 OR (b=1 AND c=1)": a or (b and c),
        "a=1 b=1 c=1": a and b and c,
        "NOT a=1 b=1": (not a) and b,
        "(a=1) (b=1 OR c=1)": a and (b or c),
        # A sequence is an AND, with the same precedence.
        "a=1 OR b=1 c=1": a or (b and c),
        "a=1 b=1 OR c=1": (a and b) or c,
        "a=1 b=1 AND c=1": a and b and c,
        "a=1 OR NOT b=1 c=1": a or ((not b) and c),
        "NOT (a=1 b=1) OR c=1": (not (a and b)) or c,
    }
    for expression, expected in cases.items():
        assert evaluator.compile(expression, strict=True)(data) is expected, expression


def test_random_expressions_without_parentheses_follow_the_precedence(evaluator):
    rng = random.Random(6122026)
    files = [random_file(rng) for _ in range(40)]
    for _ in range(300):
        # OR between groups of conditions joined by AND or by nothing.
        groups, parts = [], []
        for group_index in range(rng.randint(1, 4)):
            atoms = []
            for atom_index in range(rng.randint(1, 3)):
                key, op, value, quoted = rng.choice(CONDITIONS)
                negated = rng.random() < 0.3
                text = ("NOT " if negated else "") + render(key, op, value, quoted)
                atoms.append((key, op, value, quoted, negated))
                if atom_index:
                    parts.append(rng.choice([" AND ", " "]))
                parts.append(text)
            groups.append(atoms)
            parts.append(" OR ")
        text = "".join(parts[:-1])

        def expected(data, groups=groups):
            return any(all(model_condition(key, op, value, quoted, data) is not negated
                           for key, op, value, quoted, negated in atoms)
                       for atoms in groups)
        predicate = evaluator.compile(text, strict=True)
        for data in files:
            assert predicate(data) is expected(data), (text, data)


@pytest.mark.parametrize("word", ["ORANGE", "NOTES", "ANDROID", "or", "and",
                                  "not", "Not", "OR-1", "NOT.txt"])
def test_words_that_are_not_operators(evaluator, word):
    data = {"path": f"/photos/{word}/a.jpg", "tags": [word]}
    assert evaluator.compile(word, strict=True)(data)
    assert not evaluator.compile(word, strict=True)({"path": "/x"})
    assert evaluator.compile(f"tags={word}", strict=True)(data)
    assert evaluator.compile(f"tags=x OR {word}", strict=True)(data)


@pytest.mark.parametrize("value", ["AND", "OR", "NOT"])
def test_uppercase_operators_are_values_only_in_quotes(evaluator, value):
    with pytest.raises(ValueError):
        evaluator.compile(f"tags={value}", strict=True)
    assert evaluator.compile(f'tags="{value}"', strict=True)({"tags": [value]})


@pytest.mark.parametrize("expression", [
    "tags=AI)", "(tags=AI", "tags=AI OR", "AND tags=AI", "tags=AI AND",
    "NOT", "tags=AI NOT", "OR", "()", "tags=AI ()", 'tags="AI', "tags=>3",
    "tags=AI OR OR rating=1", "tags=AI AND AND rating=1", "NOT AND tags=AI",
    "OR tags=AI", "tags=AI OR AND rating=1",
])
def test_syntax_errors(evaluator, expression):
    with pytest.raises(ValueError):
        evaluator.compile(expression, strict=True)
    assert evaluator.compile(expression)({"tags": ["ai"]}) is False


# --- What is sent to Baloo ------------------------------------------------

# A file as Baloo indexes it: numbers, dates and the words of the tags.
def baloo_term_holds(term, data):
    """Whether Baloo finds the file by one term of _narrowed_query."""
    match = re.fullmatch(r"(\w+)(>=|<=|=|>|<|:)(.+)", term)
    key, op, value = match.groups()
    if key == "tags":
        words = [normalize_text(tag).lower() for tag in data.get("tags", [])]
        return any(word.startswith(normalize_text(value).lower()) for word in words)
    left = data.get(key)
    if left is None:
        return False
    if key in ("modified", "changed"):
        return {">=": left >= value, "<": left < value, "=": left == value,
                ">": left > value, "<=": left <= value}[op]
    if key == "title":
        return op == "=" and value.lower() in left.lower().split()
    if not re.fullmatch(r"0|[1-9]\d*", value):
        return False  # Baloo finds nothing for "rating=05".
    value = int(value)
    return {">=": left >= value, "<=": left <= value, "=": left == value,
            ">": left > value, "<": left < value}[op]


def baloo_terms_hold(terms, data):
    """Whether Baloo finds the file by the terms of an expression."""
    return all(
        any(baloo_terms_hold(branch, data) for branch in term)
        if isinstance(term, _AnyOf) else
        all(baloo_term_holds(single, data) for single in term[2].split(" "))
        for term in terms)


PUSHED_CONDITIONS = [
    "rating>=3", "rating=5", "rating<2", "rating==4", "rating<=1", "rating>4",
    "width>1920", "height<=1080", "width=800",
    "tags=travel", "tags==Family", "tags=Xapón", "tags=xapon",
    "modified>=2024-01-01", "modified<2024-06-01", "modified=2024-05-31",
    "modified>2023-12-31", "modified<=2024-01-01", "modified==2024-06-01",
    "tags!=work", "rating!=5", "title=Sunset", "width>height", "NOT rating>=3",
    "rating=05", "rating>=03", "width<=01080", "height==0800", "rating=00",
    "tags=XAPÓN", "rating:5", "width:1920", "height:80",
]


def random_pushed_file(rng):
    data = {"path": "/x.jpg"}
    if rng.random() < 0.85:
        data["rating"] = rng.randint(0, 5)
    for key in ("width", "height"):
        if rng.random() < 0.85:
            data[key] = rng.choice([800, 1080, 1920, 1921, 4000])
    if rng.random() < 0.85:
        tags = rng.sample(["Travel/Xapón/Kyoto", "Family", "work", "travel"],
                          rng.randint(0, 3))
        data["tags"] = BalooTools._expand_tags(tags) if tags else []
    data["modified"] = rng.choice(["2023-12-30", "2023-12-31", "2024-01-01",
                                   "2024-05-31", "2024-06-01", "2024-06-02"])
    data["title"] = "Sunset"
    return data


def test_baloo_terms_never_leave_out_a_file_the_expression_accepts(evaluator):
    """Baloo is sent the conditions it can look for itself (see
    _narrowed_query): it must find every file the expression accepts."""
    rng = random.Random(1206)
    files = [random_pushed_file(rng) for _ in range(200)]
    alternatives = 0
    for _ in range(400):
        parts = rng.sample(PUSHED_CONDITIONS, rng.randint(1, 4))
        joiners = [rng.choice([" AND ", " ", " OR "]) for _ in parts[1:]]
        text = parts[0] + "".join(j + p for j, p in zip(joiners, parts[1:]))
        if rng.random() < 0.3:
            text = f"NOT ({text})" if rng.random() < 0.5 else f"({text}) {parts[0]}"
        predicate = evaluator.compile(text, strict=True)
        terms = _baloo_terms(predicate)
        alternatives += any(isinstance(term, _AnyOf) for term in terms)
        for data in files:
            if predicate(data):
                assert baloo_terms_hold(terms, data), (text, terms, data)
    assert alternatives > 50


def test_dates_sent_to_baloo_keep_a_day_each_side():
    """Baloo compares with the start of the day: the terms it is sent find
    the files of the days at the edges too."""
    predicate = EvaluateExpression().compile("modified>=2024-03-10 modified<=2024-03-20")
    assert [term for *_rest, term in _baloo_terms(predicate)] == [
        "modified>=2024-03-09", "modified<2024-03-22"]
    day = datetime.date(2024, 3, 10)
    for offset in range(-3, 15):
        date = (day + datetime.timedelta(days=offset)).isoformat()
        data = {"modified": date}
        assert predicate(data) is ("2024-03-10" <= date <= "2024-03-20")


# --- The data a file is compared by ---------------------------------------

@pytest.fixture
def searcher(monkeypatch):
    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda self, path: None)
    return BagheeraSearcher()


@pytest.mark.parametrize("having, expected", [
    ("tags=Maria", True), ("tags=maría", True), ("tags=Callas", True),
    ("tags=Person", True), ("tags='Person/María Callas'", True),
    ("tags=Person/María_Callas", True), ("tags='María Callas'", True),
    ("tags='maria callas'", True), ("tags=María_Callas", True),
    ("tags=='María Callas'", True), ("tags=='maría callas'", False),
    ("tags!='María Callas'", False), ("NOT tags='María Callas'", False),
    # Neither a part of a level nor of the path is one.
    ("tags='Callas María'", False), ("tags='María'", True),
    ("tags='Person/María'", False), ("tags!='María C'", True),
    ("tags=Mar", False), ("tags:Mar", True), ("tags!=Callas", False),
    ("tags!=Opera", True), ("tags=Kyoto", True), ("tags=Xapon", True),
    ("tags='Travel/Xapón'", False), ("tags:Travel/Xap", True),
])
def test_tags_are_compared_by_every_level_and_word(searcher, monkeypatch, having, expected):
    import importlib
    search_module = importlib.import_module("bagheerasearch.core.search_lib.search")
    tags = BalooTools._expand_tags(["Person/María Callas", "Travel/Xapón/Kyoto"])
    monkeypatch.setattr(search_module, "get_xattr_terms",
                        lambda _file_id, _comments=True: {"tags": tags})
    predicate, needs = _having_filter(having)
    info = searcher._get_item_info({"path": "/a.jpg"}, 1, needs)
    assert predicate(info) is expected
