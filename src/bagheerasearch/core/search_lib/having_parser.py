"""The syntax of the HAVING expressions.

Conditions combined with NOT, AND and OR, in that order of precedence, and
parentheses. Conditions written one after the other are joined with AND, with
the same precedence as an AND written out ("a OR b c" is "a OR (b AND c)").

A condition is a name, an operator and a value, which may be missing
("tags="), or a text alone. AND, OR and NOT are only operators in uppercase,
and an uppercase AND, OR or NOT is never a value or a word: "tags=AI OR" is a
syntax error, not a search for the word "OR" in the path.

A general parsing library took longer to load than most searches.
"""
import re


class Quoted(str):
    """A quoted text of an expression: always a literal, never the name of a
    property to compare with."""
    __slots__ = ()


# A word has the letters and digits of any script and most symbols: "AT&T",
# "O'Brien", "C#". Those that separate, choose or open a quote elsewhere are
# an error, or "tags=a,b", "*.jpg" and "“a b”" would find nothing without
# telling why. A logical operator is a whole word: "ORANGE" and "NOT-x" are
# texts.
_TOKEN = re.compile(
    r"""\s*(?:"""
    r"""'(?P<single>[^'\r\n]*)'|"(?P<double>[^"\r\n]*)"|"""
    r"""(?P<symbol>==|>=|<=|!=|!:|[=><:()])|"""
    r"""(?P<word>(?!['‘’!])(?:[^\s()<>=:!"“”„«»,;|*?]|!(?![=:]))+)|"""
    r"""(?P<end>\Z))""")
# A word of symbols alone, as "&&", is no text to look for.
_SYMBOLS = re.compile(r"[!#-,:-@\[\]^`{-~]+")
_LOGICAL = frozenset(("AND", "OR", "NOT"))
_PARENTHESES = frozenset("()")

# The kinds of token: a text (a quoted one is a Quoted), a comparison
# operator, and a word or symbol of the syntax, "" at the end.
_TEXT, _OPERATOR, _SYNTAX = range(3)


def _tokens(expression: str) -> list:
    """Return the (kind, text, position) tokens of an expression."""
    tokens = []
    position = 0
    while True:
        match = _TOKEN.match(expression, position)
        if match is None:
            rest = expression[position:].lstrip()
            raise _wrong_symbol(rest[0], len(expression) - len(rest))
        kind = match.lastgroup
        text = match[kind]
        start = match.start(kind)
        if kind == "word" and _SYMBOLS.fullmatch(text):
            raise _wrong_symbol(text[0], start)
        position = match.end()
        if kind == "word" and text not in _LOGICAL:
            tokens.append((_TEXT, text, start))
        elif kind in ("single", "double"):
            tokens.append((_TEXT, Quoted(text), start - 1))
        elif kind == "symbol" and text not in _PARENTHESES:
            tokens.append((_OPERATOR, text, start))
        else:
            tokens.append((_SYNTAX, text, start))
            if kind == "end":
                return tokens


def _unexpected(text: str, position: int) -> ValueError:
    if not text:
        return ValueError("the expression is not complete")
    return ValueError(f"unexpected {text!r} at character {position + 1}")


def _wrong_symbol(symbol: str, position: int) -> ValueError:
    return ValueError(f"unexpected {symbol!r} at character {position + 1}; "
                      "a text with that symbol goes in quotes")


def parse_having(expression: str, condition, negate, join):
    """Parse a HAVING expression.

    Args:
        expression: The expression.
        condition: Function(texts) called with each condition: its name,
            operator and value, the last one or two missing when they are
            not written.
        negate: Function(value) called with what a NOT applies to.
        join: Function(combine, values) called with what several AND (all)
            or OR (any) join.

    Returns:
        What the last function called returned.

    Raises:
        ValueError: The expression has a syntax error.
    """
    tokens = _tokens(expression)
    index = 0

    def joined(combine, values):
        return values[0] if len(values) == 1 else join(combine, values)

    def any_of():
        nonlocal index
        values = [all_of()]
        while tokens[index][:2] == (_SYNTAX, "OR"):
            index += 1
            values.append(all_of())
        return joined(any, values)

    def all_of():
        nonlocal index
        values = [one()]
        while True:
            token = tokens[index][:2]
            if token == (_SYNTAX, "AND"):
                index += 1
            elif token[0] != _TEXT and token not in (
                    (_SYNTAX, "NOT"), (_SYNTAX, "(")):
                return joined(all, values)
            values.append(one())

    def one():
        nonlocal index
        kind, text, position = tokens[index]
        index += 1
        if kind == _TEXT:
            texts = [text]
            if tokens[index][0] == _OPERATOR:
                texts.append(tokens[index][1])
                index += 1
                if tokens[index][0] == _TEXT:
                    texts.append(tokens[index][1])
                    index += 1
            return condition(texts)
        if (kind, text) == (_SYNTAX, "NOT"):
            return negate(one())
        if (kind, text) == (_SYNTAX, "("):
            value = any_of()
            if tokens[index][:2] != (_SYNTAX, ")"):
                raise _unexpected(*tokens[index][1:])
            index += 1
            return value
        raise _unexpected(text, position)

    value = any_of()
    if tokens[index][:2] != (_SYNTAX, ""):
        raise _unexpected(*tokens[index][1:])
    return value
