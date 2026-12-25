"""The syntax of the HAVING expressions, without what they mean."""
import pytest

from bagheerasearch.core.search_lib.having_parser import Quoted, parse_having


def tree(expression):
    return parse_having(
        expression, tuple, lambda value: ("not", value),
        lambda combine, values: (combine.__name__, *values))


@pytest.mark.parametrize("expression, expected", [
    ("a", ("a",)),
    (" a = b ", ("a", "=", "b")),
    ("a>=1", ("a", ">=", "1")),
    ("a!:b", ("a", "!:", "b")),
    ("a=", ("a", "=")),
    ("a= AND b", ("all", ("a", "="), ("b",))),
    ("ñandú:c/d.e-f\\g", ("ñandú", ":", "c/d.e-f\\g")),
    ("a='b c'", ("a", "=", "b c")),
    ("a=\"it's\"", ("a", "=", "it's")),
    ("a=''", ("a", "=", "")),
    ("a='(b OR'", ("a", "=", "(b OR")),
    ("a b", ("all", ("a",), ("b",))),
    ("a OR b c", ("any", ("a",), ("all", ("b",), ("c",)))),
    ("a AND b OR c", ("any", ("all", ("a",), ("b",)), ("c",))),
    ("a AND (b OR c)", ("all", ("a",), ("any", ("b",), ("c",)))),
    ("NOT a AND b", ("all", ("not", ("a",)), ("b",))),
    ("NOT NOT a", ("not", ("not", ("a",)))),
    ("NOT(a b)c", ("all", ("not", ("all", ("a",), ("b",))), ("c",))),
    ("((a))", ("a",)),
    ("a\nAND\tb", ("all", ("a",), ("b",))),
    # Only whole words in uppercase are operators.
    ("ORANGE or NOT-x", ("all", ("ORANGE",), ("or",), ("NOT-x",))),
    ("a='AND'", ("a", "=", "AND")),
])
def test_syntax(expression, expected):
    assert tree(expression) == expected


@pytest.mark.parametrize("expression, message", [
    ("", "not complete"),
    ("a AND", "not complete"),
    ("a OR OR b", "unexpected 'OR' at character 6"),
    ("AND a", "unexpected 'AND' at character 1"),
    ("a=OR", "not complete"),
    ("(a", "not complete"),
    ("a)", r"unexpected '\)' at character 2"),
    ("()", r"unexpected '\)' at character 2"),
    ("a==>b", "unexpected '>' at character 4"),
    ("=b", "unexpected '=' at character 1"),
    ("a='b", "unexpected \"'\" at character 3"),
    ("a  & b", "unexpected '&' at character 4"),
])
def test_syntax_errors(expression, message):
    with pytest.raises(ValueError, match=message):
        tree(expression)


def test_quoted_texts_are_told_from_words():
    assert [type(text) for text in tree("a='b'")] == [str, str, Quoted]
    assert [type(text) for text in tree('"a"=b')] == [Quoted, str, str]
