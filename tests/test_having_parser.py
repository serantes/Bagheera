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
    # Most symbols, letters with marks and the spaces of any script.
    ("a=AT&T b=O'Brien", ("all", ("a", "=", "AT&T"), ("b", "=", "O'Brien"))),
    ("a=C# b=C++", ("all", ("a", "=", "C#"), ("b", "=", "C++"))),
    ("a=P!nk", ("a", "=", "P!nk")),
    ("a=Yahoo! b!=c", ("all", ("a", "=", "Yahoo!"), ("b", "!=", "c"))),
    ("a=O’Brien", ("a", "=", "O’Brien")), ("a=「b」★", ("a", "=", "「b」★")),
    ("a=हिन्दी", ("a", "=", "हिन्दी")), ("a=cafe\u0301", ("a", "=", "cafe\u0301")),
    ("a=b\u3000c\u00a0d", ("all", ("a", "=", "b"), ("c",), ("d",))),
    ("a='x'b", ("all", ("a", "=", "x"), ("b",))), ("a - b", ("all", ("a",), ("-",), ("b",))),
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
    ("a  & b", "unexpected '&' at character 4; a text with that symbol goes in quotes"),
    ("a && b", "unexpected '&' at character 3"), ("a + b", r"unexpected '\+' at character 3"),
    # They separate, choose or quote elsewhere.
    ("a=b,c", "unexpected ',' at character 4"), ("a=b; c", "unexpected ';' at character 4"),
    ("a=b|c", r"unexpected '\|' at character 4"), ("a:*.b", r"unexpected '\*' at character 3"),
    ("a=b?", r"unexpected '\?' at character 4"), ("a=“b c”", "unexpected '“' at character 3"),
    ("a=‘b c’", "unexpected '‘' at character 3"), ("!a", "unexpected '!' at character 1"),
])
def test_syntax_errors(expression, message):
    with pytest.raises(ValueError, match=message):
        tree(expression)


def test_quoted_texts_are_told_from_words():
    assert [type(text) for text in tree("a='b'")] == [str, str, Quoted]
    assert [type(text) for text in tree('"a"=b')] == [Quoted, str, str]
