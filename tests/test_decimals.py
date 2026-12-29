"""The numbers with decimals: the one written is the one that is shown, whatever
the index keeps, in a query and in HAVING."""
import importlib
import struct

import pytest

from bagheerasearch.core.search_lib import EvaluateExpression
from bagheerasearch.core.search_lib.search import BagheeraSearcher

search_module = importlib.import_module("bagheerasearch.core.search_lib.search")

# As the index keeps them: with the precision of the metadata, or whole.
SHOWN = {2.2: 2.200000047683716, 3.3: 3.299999952316284, 4.0: 4, 4.5: 4.5,
         5.6: 5.599999904632568, 29.97: 29.97}


def test_the_kept_values_are_those_of_the_metadata():
    for shown, kept in SHOWN.items():
        assert kept in (shown, struct.unpack("f", struct.pack("f", shown))[0])


@pytest.mark.parametrize("number", [*SHOWN, 3.0, 3.35])
def test_having_compares_the_number_that_is_shown(number):
    def found(operator, text=repr(number)):
        accepts = EvaluateExpression().compile(f"photofnumber{operator}{text}")
        return [shown for shown, kept in SHOWN.items()
                if accepts({"photofnumber": kept})]
    equal = [shown for shown in SHOWN if shown == number]
    less = [shown for shown in SHOWN if shown < number]
    greater = [shown for shown in SHOWN if shown > number]
    assert found("=") == found("=", f"'{number}0'") == equal
    assert found("!=") == less + greater
    assert found("<") == less and found("<=") == less + equal
    assert found(">") == greater and found(">=") == equal + greater
    if not number.is_integer():
        assert found("==") == found(":") == equal
        assert found("!:") == less + greater


def test_having_still_finds_how_a_number_starts():
    def found(expression, value):
        return EvaluateExpression().compile(expression)({"framerate": value})
    assert found("framerate:29.9", 29.97) and found("framerate:3.29", 3.299999952316284)
    assert not found("framerate:29.8", 29.97) and not found("framerate:29", 29.97)
    # The exact text.
    assert not found("framerate==3.30", 3.299999952316284)
    assert found("framerate==3.299999952316284", 3.299999952316284)
    # The other kinds of number, and a number that is too great.
    assert found("framerate=16777217", 16777217)
    assert not found("framerate=16777217", 16777216)
    assert found("framerate<1e300", 29.97) and not found("framerate=1.5e300", 29.97)
    assert found("framerate=-3.3", -3.299999952316284)
    assert not found("framerate>-3.3", -3.299999952316284)


@pytest.mark.parametrize(("query", "expected"), [
    ("photofnumber=3.3", "(photofnumber>=3.299999952316284 AND photofnumber<=3.3)"),
    ("photofnumber==2.20", "(photofnumber>=2.2 AND photofnumber<=2.200000047683716)"),
    ("photoFNumber >= 3.3", "photoFNumber>=3.299999952316284"),
    ("photofnumber<='2.2'", "photofnumber<=2.200000047683716"),
    # A quote alone, or something after the number: not a number.
    ("photofnumber<=5.6'", "photofnumber<=5.6'"),
    ("photofnumber>'5.6", "photofnumber>'5.6"),
    ("photofnumber>'5.6'x", 'photofnumber>"5.6"x'),
    ("photofnumber=5.6:3", "photofnumber=5.6:3"),
    # Baloo's own > and < find the number too.
    ("photofnumber>3.3", "photofnumber>=3.3000000000000003"),
    ("photofnumber<3.3", "photofnumber<=3.2999999523162837"),
    ('photofnumber>"4"', "photofnumber>=4.000000000000001"),
    ("photofnumber<4.0", "photofnumber<=3.9999999999999996"),
    # How a longer number starts, as before.
    ("photofnumber:3.3", "(photofnumber:3.3 OR (photofnumber>=3.299999952316284 "
                         "AND photofnumber<=3.3))"),
    ("framerate:05.6", "(framerate:05.6 OR (framerate>=5.599999904632568 "
                       "AND framerate<=5.6))"),
    # As the index writes it.
    ("photofnumber=4.0", "photofnumber=4"), ("photofnumber:04", "photofnumber=4"),
    ("photofnumber=.5", "photofnumber=0.5"), ("photofnumber>=+4", "photofnumber>=4"),
    ("beach (framerate=2.50 OR tags:x)", "beach (framerate=2.5 OR tags:x)"),
    # The index has no signs, nor is this a number.
    ("photogpslongitude=-3.3", "photogpslongitude=-3.3"),
    ("photogpslongitude<0", "photogpslongitude<0"),
    ("photofnumber>2,8", "photofnumber>2,8"), ("photofnumber=", "photofnumber="),
    ("photofnumber:1e999", "photofnumber:1e999"),
    # Other properties and texts.
    ("width>3.3 title=3.3 xphotofnumber=3.3", "width>3.3 title=3.3 xphotofnumber=3.3"),
    ('"photofnumber=3.3"', '"photofnumber_=_3.3"'),
])
def test_a_query_asks_for_the_number_that_is_shown(monkeypatch, query, expected):
    monkeypatch.setattr(BagheeraSearcher, "_load_baloo_wrapper", lambda self, path: None)
    if query.startswith('"'):
        expected = query
    assert BagheeraSearcher().parse_properties(query) == expected
    assert search_module._split_decimals(None) is None
