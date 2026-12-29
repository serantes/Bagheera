import pytest
from bagheerasearch.core.search_lib.search import EvaluateExpression


@pytest.fixture
def eval_expr():
    return EvaluateExpression()


# === BASIC OPERATORS ===

def test_basic_equality(eval_expr):
    func = eval_expr.compile("mimetype=image/jpeg")
    assert func({"mimetype": "image/jpeg"}) is True
    assert func({"mimetype": "text/plain"}) is False


# The words of the types, sorted, as the index has them.
JPEG, SVG = ["image", "jpeg"], ["+", "image", "svg", "xml"]
ZIP, EPUB = ["application", "zip"], ["+", "application", "epub", "zip"]


@pytest.mark.parametrize(("expression", "accepted"), [
    ("mimetype=image/jpeg", [JPEG]),
    ("mimetype==image/jpeg", [JPEG]),
    ("mimetype=IMAGE/JPEG", [JPEG]),
    ("mimetype==IMAGE/JPEG", []),
    # The whole type: not the ones that have more words.
    ("mimetype=application/zip", [ZIP]),
    ("mimetype='application/epub+zip'", [EPUB]),
    ("mimetype=image/svg", []),
    ("mimetype:application/zip", [ZIP, EPUB]),
    ("mimetype:image/jp", [JPEG]),
    ("mimetype:image/peg", []),
    ("mimetype!=image/jpeg", [SVG, ZIP, EPUB, "Unknown", None]),
    ("mimetype!:application/zip", [JPEG, SVG, "Unknown", None]),
    # A single word is one of the words of the type.
    ("mimetype=image", [JPEG, SVG]),
    ("mimetype:jp", [JPEG]),
    ("mimetype!=image", [ZIP, EPUB, "Unknown", None]),
])
def test_whole_mime_types(eval_expr, expression, accepted):
    accepts = eval_expr.compile(expression, strict=True)
    assert [value for value in (JPEG, SVG, ZIP, EPUB, "Unknown", None)
            if accepts({"mimetype": value})] == accepted


def test_a_number_is_not_found_by_its_digits(eval_expr):
    """"rating:1" found the files rated 10 too: Baloo finds the number."""
    for expression, accepted in (
            ("rating:1", [1]), ("rating:10", [10]), ("rating!:1", [10, 7, None]),
            ("rating:'1'", [1])):
        accepts = eval_expr.compile(expression)
        assert [value for value in (1, 10, 7, None)
                if accepts({"rating": value})] == accepted, expression
    # The digits of a text are still looked for.
    assert eval_expr.compile("title:19")({"title": "1984 - 1994"})
    assert eval_expr.compile("modified:2024")({"modified": "2024-03-01"})


@pytest.mark.parametrize("written", ["María", "MARÍA", "maria", "Mari\u0301a", "màría"])
def test_accents_are_ignored_as_in_baloo(eval_expr, written):
    for stored in ("María Callas", "Mari\u0301a Callas", "Maria Callas"):
        data = {"title": stored}
        assert eval_expr.compile(f'title="{written} callas"')(data)
        assert eval_expr.compile(f'title:"{written}"')(data)
        assert not eval_expr.compile(f'title!="{written} callas"')(data)
        assert not eval_expr.compile(f'title!:"{written}"')(data)
        assert eval_expr.compile(f'title=="{written} Callas"')(data) is \
            (stored == f"{written} Callas")


def test_accents_do_not_change_the_order(eval_expr):
    assert eval_expr.compile("title<f")({"title": "Élite"})
    assert not eval_expr.compile("title>f")({"title": "Élite"})


def test_not_equal(eval_expr):
    # Bagheera supports != even if Baloo doesn't do it natively
    func = eval_expr.compile("rating != 5")
    assert func({"rating": "4"}) is True
    assert func({"rating": "5"}) is False


def test_property_comparison(eval_expr):
    # Comparison of two fields: "width > height"
    func = eval_expr.compile("width > height")
    assert func({"width": 1920, "height": 1080}) is True
    assert func({"width": 800, "height": 1200}) is False


def test_logical_operators(eval_expr):
    # Combination of AND, OR and NOT
    expr = "(type=Audio OR type=Video) AND NOT artist=Unknown"
    func = eval_expr.compile(expr)

    assert func({"type": "Audio", "artist": "Pink Floyd"}) is True
    assert func({"type": "Video", "artist": "Unknown"}) is False
    assert func({"type": "Image", "artist": "Pink Floyd"}) is False


def test_tags_matching(eval_expr):
    # Simulates the behavior of searching in tag lists
    func = eval_expr.compile("tags:vacaciones")
    data = {"tags": ["Personal", "Vacaciones", "2024"]}
    assert func(data) is True

    data_no_match = {"tags": ["Trabajo", "Urgente"]}
    assert func(data_no_match) is False


def test_case_sensitivity(eval_expr):
    # '==' is strict, ':' is flexible
    func_strict = eval_expr.compile("filename == Report.pdf")
    assert func_strict({"filename": "Report.pdf"}) is True
    assert func_strict({"filename": "report.pdf"}) is False


# === ADDITIONAL OPERATOR TESTS ===

# Equality variants
def test_operator_eq(eval_expr):
    """Test the '=' operator (case-insensitive equal)."""
    func = eval_expr.compile("artist='Pink Floyd'")
    assert func({"artist": "Pink Floyd"}) is True
    assert func({"artist": "pink floyd"}) is True
    assert func({"artist": "Pink"}) is False


def test_operator_colon(eval_expr):
    """Test the ':' operator (contains)."""
    func = eval_expr.compile("tags:vacaciones")
    data = {"tags": ["Personal", "Vacaciones", "2024"]}
    assert func(data) is True
    data_no = {"tags": ["Trabajo", "Urgente"]}
    assert func(data_no) is False


def test_operator_not_contains(eval_expr):
    """Test the '!:' operator (does not contain).

    For list values, no item may contain the searched value: 'tags!:X' is
    'NOT tags:X'.
    """
    func = eval_expr.compile("tags!:Trabajo")
    assert func({"tags": ["Personal", "Vacaciones"]}) is True
    # One tag contains "Trabajo" -> False
    assert func({"tags": ["Trabajo", "Vacaciones"]}) is False
    assert func({"tags": ["Trabajo", "MiTrabajo"]}) is False
    # Single string value: "Trabajo" contains "Trabajo" -> False
    assert func({"tags": "Trabajo"}) is False
    assert func({"tags": []}) is True


def test_not_equal_on_lists_is_not_equal(eval_expr):
    """'tags!=X' used to keep the files with X and any other tag."""
    func = eval_expr.compile("tags!=Urgente")
    assert func({"tags": ["Urgente", "Trabajo"]}) is False
    assert func({"tags": ["Trabajo"]}) is True
    assert func({}) is True
    data = {"tags": ["Urgente", "Trabajo"]}
    assert func(data) == eval_expr.compile("NOT tags=Urgente")(data)


def test_quoted_values_are_literal(eval_expr):
    """Only unquoted values name another property of the file."""
    data = {"tags": ["Location"], "location": "Vigo", "width": 3, "height": 2}
    assert eval_expr.compile('tags="Location"')(data) is True
    assert eval_expr.compile("tags='Location'")(data) is True
    # A tag may be called as a property: the two are looked for.
    assert eval_expr.compile("tags=Location")(data) is True
    assert eval_expr.compile("tags=Location")({**data, "tags": ["Vigo"]}) is True
    assert eval_expr.compile("tags='Location'")({**data, "tags": ["Vigo"]}) is False
    assert eval_expr.compile("width > height")(data) is True
    assert eval_expr.compile('width > "height"')(data) is False


def test_strict_compile_reports_syntax_errors(eval_expr):
    with pytest.raises(ValueError, match="HAVING"):
        eval_expr.compile("rating>=3 (", strict=True)


def test_compiled_expressions_are_reused(eval_expr):
    assert eval_expr.compile("rating>3") is eval_expr.compile("rating>3")


def test_operator_greater_than(eval_expr):
    """Test the '>' operator for numeric and string comparison."""
    func = eval_expr.compile("rating > 3")
    assert func({"rating": "5"}) is True
    assert func({"rating": "2"}) is False
    assert func({"rating": "3"}) is False


def test_operator_less_than(eval_expr):
    """Test the '<' operator for numeric comparison."""
    func = eval_expr.compile("rating < 4")
    assert func({"rating": "3"}) is True
    assert func({"rating": "5"}) is False
    assert func({"rating": "4"}) is False


def test_operator_greater_equal(eval_expr):
    """Test the '>=' operator."""
    func = eval_expr.compile("rating >= 4")
    assert func({"rating": "4"}) is True
    assert func({"rating": "5"}) is True
    assert func({"rating": "3"}) is False


def test_operator_less_equal(eval_expr):
    """Test the '<=' operator."""
    func = eval_expr.compile("rating <= 3")
    assert func({"rating": "3"}) is True
    assert func({"rating": "2"}) is True
    assert func({"rating": "4"}) is False


# === LOGICAL OPERATORS ===

def test_simple_and(eval_expr):
    func = eval_expr.compile("type=Audio AND rating=5")
    assert func({"type": "Audio", "rating": "5"}) is True
    assert func({"type": "Audio", "rating": "4"}) is False
    assert func({"type": "Video", "rating": "5"}) is False


def test_simple_or(eval_expr):
    func = eval_expr.compile("type=Audio OR type=Video")
    assert func({"type": "Audio"}) is True
    assert func({"type": "Video"}) is True
    assert func({"type": "Image"}) is False


def test_simple_not(eval_expr):
    func = eval_expr.compile("NOT type=Audio")
    assert func({"type": "Video"}) is True
    assert func({"type": "Audio"}) is False


def test_not_without_condition(eval_expr):
    """NOT alone without a condition may produce different behaviors."""
    # This tests that the grammar handles 'NOT' by itself gracefully
    # (it should fail to compile and return a falsy evaluator, or handle it)
    func = eval_expr.compile("NOT")
    # This will likely return False because the grammar can't parse it
    assert callable(func)


# === IMPLICIT AND ===

def test_implicit_and(eval_expr):
    """Test that two expressions without explicit AND are implicitly ANDed."""
    func = eval_expr.compile("type=Audio rating=5")
    assert func({"type": "Audio", "rating": "5"}) is True
    assert func({"type": "Audio", "rating": "3"}) is False


def test_implicit_and_free_text(eval_expr):
    """Test free text search (matches against 'path' field)."""
    func = eval_expr.compile("vacaciones")
    data = {"path": "/home/user/vacaciones/foto.jpg"}
    assert func(data) is True

    data_no_match = {"path": "/home/user/trabajo/foto.jpg"}
    assert func(data_no_match) is False


# === NESTED PARENTHESES ===

def test_nested_parentheses(eval_expr):
    expr = "((type=Audio OR type=Video) AND (rating >= 4))"
    func = eval_expr.compile(expr)
    assert func({"type": "Audio", "rating": "5"}) is True
    assert func({"type": "Audio", "rating": "3"}) is False
    assert func({"type": "Image", "rating": "5"}) is False


def test_complex_nested_expression(eval_expr):
    expr = "NOT (type=Image AND rating < 3)"
    func = eval_expr.compile(expr)
    assert func({"type": "Audio", "rating": "5"}) is True
    assert func({"type": "Image", "rating": "5"}) is True
    assert func({"type": "Image", "rating": "2"}) is False


# === EMPTY / INVALID INPUTS ===

def test_empty_expression(eval_expr):
    func = eval_expr.compile("")
    assert callable(func)
    assert func({"type": "Audio"}) is True  # Empty expression matches all


def test_whitespace_expression(eval_expr):
    func = eval_expr.compile("   ")
    assert callable(func)
    assert func({"type": "Audio"}) is True


def test_none_expression(eval_expr):
    func = eval_expr.compile(None)  # type: ignore
    assert callable(func)
    assert func({"type": "Audio"}) is True


def test_invalid_expression(eval_expr):
    """An invalid expression should return a callable that returns False."""
    func = eval_expr.compile("== == === ")
    assert callable(func)
    # Invalid syntax -> compilation fails -> returns lambda: False
    assert func({"any": "thing"}) is False


# === EMPTY VALUE QUERIES ===

def test_empty_value_equals(eval_expr):
    """tags=\"\" should match files with no tags."""
    func = eval_expr.compile('tags=""')
    assert func({"tags": ""}) is True
    assert func({"tags": []}) is True
    assert func({"tags": ["algo"]}) is False


def test_empty_value_not_equal(eval_expr):
    """tags!=\"\" should match files with at least one tag."""
    func = eval_expr.compile('tags!=""')
    assert func({"tags": ["algo"]}) is True
    assert func({"tags": ""}) is False
    assert func({"tags": []}) is False


def test_empty_value_contains(eval_expr):
    """tags: should match files with empty tags."""
    # property: (no value) means "check if property is empty"
    func = eval_expr.compile("tags:")
    assert func({"tags": ""}) is True
    assert func({"tags": []}) is True


def test_empty_value_not_contains(eval_expr):
    """tags!: should match files with non-empty tags."""
    func = eval_expr.compile("tags!:")
    assert func({"tags": ["algo"]}) is True
    assert func({"tags": ""}) is False
    assert func({"tags": []}) is False


# === LIST-TYPE VALUE HANDLING ===

def test_list_any_match(eval_expr):
    """When a property is a list, the condition matches if ANY item matches."""
    func = eval_expr.compile("tags=Urgente")
    data = {"tags": ["Personal", "Urgente", "2024"]}
    assert func(data) is True

    data_no = {"tags": ["Personal", "Vacaciones"]}
    assert func(data_no) is False


def test_empty_list_equals(eval_expr):
    """Empty list should be treated as empty value."""
    func = eval_expr.compile("tags=something")
    assert func({"tags": []}) is False


def test_list_with_colon(eval_expr):
    """Contains operator (:) with list values."""
    func = eval_expr.compile("tags:Personal")
    data = {"tags": ["Personal", "Vacaciones"]}
    assert func(data) is True

    data_partial = {"tags": ["Person"]}
    assert func(data_partial) is False


# === QUOTED VALUES ===

def test_quoted_string_value(eval_expr):
    func = eval_expr.compile("artist='Pink Floyd'")
    assert func({"artist": "Pink Floyd"}) is True
    assert func({"artist": "The Wall"}) is False


def test_double_quoted_string_value(eval_expr):
    func = eval_expr.compile('artist="Pink Floyd"')
    assert func({"artist": "Pink Floyd"}) is True
