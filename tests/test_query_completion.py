"""Tests of the context-aware completion of the search fields."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QLineEdit, QPushButton)

from bagheerainfo.gui.querycompleter import QueryCompleter
from bagheerainfo.gui.querycompletion import (
    _DATES,    HAVING, HAVING_PROPERTIES, QUERY, QUERY_PROPERTIES, apply_suggestion, complete)
from bagheerasearch.core.query_parser_lib import parse_date
from bagheerasearch.tools.baloo_tools.baloo_tools import PROPERTIES_ID_MAP
from bagheerasearch.tools.baloo_tools.file_show import PROPERTY_NAMES

BALOO_OPERATORS = [":", "=", "==", ">", ">=", "<", "<="]
ALL_OPERATORS = [":", "!:", "=", "==", "!=", ">", ">=", "<", "<="]


def offered(text, kind=None, **options):
    """Texts offered at the "|" of a query, or at its end."""
    cursor = text.find("|")
    cursor = len(text) if cursor < 0 else cursor
    completion = complete(text.replace("|", ""), cursor, **options)
    return [s.text for s in completion.suggestions if kind in (None, s.kind)]


def accept(text, choice, **options):
    """The query after choosing a suggestion, with "|" at the cursor."""
    cursor = text.index("|")
    text = text.replace("|", "")
    suggestion = next(s for s in complete(text, cursor, **options).suggestions
                      if s.text == choice)
    text, cursor = apply_suggestion(text, suggestion)
    return text[:cursor] + "|" + text[cursor:]


def test_every_property_of_baloo_is_offered():
    names = {name.lower() for name in PROPERTIES_ID_MAP.values()} - {"empty"}
    assert names <= {name.lower() for name in QUERY_PROPERTIES}
    assert set(HAVING_PROPERTIES) - set(QUERY_PROPERTIES) == {"changed"}


@pytest.mark.parametrize("text, operators", [
    ("rating", BALOO_OPERATORS),
    ("cat rating ", BALOO_OPERATORS),
    ("cat HAVING rating", ALL_OPERATORS),
    ("cat HAVING a=b AND (rating ", ALL_OPERATORS),
    ("cat HAVING rating=5 SUBQUERY rating", BALOO_OPERATORS),
    ("a HAVING b SUBQUERY c HAVING rating", ALL_OPERATORS),
    ('"a HAVING b" rating', BALOO_OPERATORS),
    ("cat rating>", [">="]),
    ("cat rating!", []),
    ("cat HAVING rating!", ["!:", "!="]),
    ("folder", [":", "=", "=="]),
    ("cat HAVING type", [":", "!:", "=", "==", "!="]),
    ("vacations ", []),
    ("MODIFIED ", []),
    ("modified ", BALOO_OPERATORS),
])
def test_comparison_operators_of_each_section(text, operators):
    assert offered(text, "operator") == operators


def test_having_field_is_an_expression():
    assert offered("rating", "operator", section=HAVING, clauses=False) == ALL_OPERATORS
    assert offered("rating=5 ", section=HAVING, clauses=False) == ["AND", "OR", "NOT"]
    assert offered("chan", section=HAVING, clauses=False)[0] in ("changed", "channels")


def test_baloo_query_does_not_offer_not_nor_changed():
    for text in ("", "cat ", "cat AND ", "(", "N", "cat AND N"):
        assert "NOT" not in offered(text)
        assert "NOT" not in offered(text, clauses=False)
    assert "changed" not in offered("chan")
    assert "changed" in offered("cat HAVING chan")
    for text in ("cat HAVING ", "cat HAVING a=b AND ", "cat HAVING a=b N"):
        assert "NOT" in offered(text)
    assert "NOT" not in offered("cat HAVING NOT ")


@pytest.mark.parametrize("text, expected", [
    ("cat ", ["AND", "OR", "HAVING", "SUBQUERY", "NOT SUBQUERY"]),
    ("cat HAVING rating=5 ", ["AND", "OR", "NOT", "SUBQUERY", "NOT SUBQUERY"]),
    ("a SUBQUERY b ", ["AND", "OR", "HAVING", "SUBQUERY", "AND NOT SUBQUERY", "OR SUBQUERY",
                       "OR NOT SUBQUERY", "OR EXCLUSIVE SUBQUERY"]),
    ("a SUBQUERY b AND NOT ", ["SUBQUERY"]),
    ("a SUBQUERY b OR EXCLUSIVE ", ["SUBQUERY"]),
    ("(a ", ["AND", "OR"]),
])
def test_logical_operators_and_clauses(text, expected):
    assert offered(text) == expected


def test_subquery_field_has_no_clauses():
    assert offered("cat ", clauses=False) == ["AND", "OR"]
    assert offered("", "clause", clauses=False) == []


def test_a_word_called_like_a_property_can_be_followed_by_a_clause():
    texts = offered("album ")
    assert texts[:len(BALOO_OPERATORS)] == BALOO_OPERATORS
    assert "HAVING" in texts and "AND" in texts


@pytest.mark.parametrize("text", [
    'tags="Science ra', "tags='Science ra", "rating=", "cat tags=ra", "tags:AND"])
def test_nothing_is_offered_inside_a_value(text):
    assert [s for s in offered(text) if s != "=="] == []


def test_an_apostrophe_inside_a_word_is_not_a_quote():
    assert "AND" in offered("artist=O'Brien ")


def test_values():
    assert offered("type:")[:2] == ["Image", "Audio"]
    assert offered("type:im") == ["Image"]
    assert offered("type = doc") == ["Document"]
    assert "height" in offered("cat HAVING width>")
    assert "height" not in offered("width>")
    assert "type:Image" in offered("ima")


@pytest.mark.parametrize("text, choice, expected", [
    ("cat rat|", "rating", "cat rating|"),
    ("cat rat|ing=5", "rating", "cat rating|=5"),
    ("cat rating|", ">=", "cat rating>=|"),
    ("cat rating>|5", ">=", "cat rating>=|5"),
    ("cat hav|", "HAVING", "cat HAVING |"),
    ("cat | dog", "OR", "cat OR |dog"),
    ("(type:im|)", "Image", "(type:Image|)"),
    ("a SUBQUERY b OR|", "OR EXCLUSIVE SUBQUERY", "a SUBQUERY b OR EXCLUSIVE SUBQUERY |"),
    ("a SUBQUERY b OR |", "EXCLUSIVE SUBQUERY", "a SUBQUERY b OR EXCLUSIVE SUBQUERY |"),
])
def test_accepting_replaces_only_the_word(text, choice, expected):
    assert accept(text, choice) == expected


def test_history_replaces_the_whole_text():
    history = ["my cat rating=5", "cat rating>3", "dog"]
    assert offered("cat rat", "history", history=history) == ["cat rating>3", "my cat rating=5"]
    assert accept("cat rat|", "cat rating>3", history=history) == "cat rating>3|"
    assert offered("cat rat|ing", "history", history=history) == []


@pytest.fixture
def field():
    combo = QComboBox()
    combo.setEditable(True)
    combo.addItems(["cat HAVING rating=5"])
    combo.setEditText("")
    completer = QueryCompleter(combo, QUERY, clauses=True)
    searches = []
    combo.lineEdit().returnPressed.connect(lambda: searches.append(combo.currentText()))
    combo.show()
    combo.activateWindow()
    combo.lineEdit().setFocus()
    QApplication.processEvents()
    yield combo, completer, searches
    completer.popup.hide()
    combo.close()


def press(completer, key, modifier=Qt.NoModifier):
    popup = completer.popup
    target = popup if popup.isVisible() else completer._line_edit
    QTest.keyClick(target, key, modifier)


def type_text(completer, text):
    for char in text:
        popup = completer.popup
        QTest.keyClicks(popup if popup.isVisible() else completer._line_edit, char)


def test_a_query_written_with_the_popup(field):
    combo, completer, searches = field
    type_text(completer, "rati")
    assert completer.popup.isVisible()
    press(completer, Qt.Key_Tab)
    assert combo.currentText() == "rating"
    # The operators are offered next; the fifth one is ">=".
    assert [s.text for s in completer.suggestions()][:7] == BALOO_OPERATORS
    for _ in range(5):
        press(completer, Qt.Key_Down)
    press(completer, Qt.Key_Return)
    assert combo.currentText() == "rating>="
    assert searches == []
    type_text(completer, "8 ")
    assert "HAVING" in [s.text for s in completer.suggestions()]
    # Enter with nothing selected searches.
    press(completer, Qt.Key_Return)
    assert searches == ["rating>=8 "]
    assert not completer.popup.isVisible()


def test_control_space_and_escape(field):
    combo, completer, searches = field
    press(completer, Qt.Key_Space, Qt.ControlModifier)
    assert completer.popup.isVisible()
    assert combo.currentText() == ""
    press(completer, Qt.Key_Escape)
    assert not completer.popup.isVisible()


def test_click_and_undo(field):
    combo, completer, searches = field
    type_text(completer, "cat hav")
    popup = completer.popup
    rect = popup.visualRect(popup.model().index(0, 0))
    QTest.mouseClick(popup.viewport(), Qt.LeftButton, pos=rect.center())
    assert combo.currentText() == "cat HAVING "
    combo.lineEdit().undo()
    assert combo.currentText() == "cat hav"


def test_history_is_offered_but_not_written_by_itself(field):
    combo, completer, searches = field
    type_text(completer, "cat h")
    assert combo.currentText() == "cat h"
    suggestion = completer.suggestions()[-1]
    assert (suggestion.text, suggestion.kind) == ("cat HAVING rating=5", "history")
    completer._accept(suggestion)
    assert combo.currentText() == "cat HAVING rating=5"
    assert not completer.popup.isVisible()


def test_setting_the_text_does_not_open_the_popup(field):
    combo, completer, searches = field
    combo.setEditText("rat")
    assert not completer.popup.isVisible()


@pytest.mark.parametrize("text", ["/photos/my ", "~/Pictures/ra", "/"])
def test_a_path_is_not_a_query(text):
    assert offered(text) == []
    assert offered(text, history=[text + "x"]) == [text + "x"]


def test_the_value_of_an_option_is_not_a_word():
    assert offered("cat --type im") == ["Image"]
    assert offered("cat --limit ") == []
    assert "SUBQUERY" in offered("cat --type image ")


def test_a_field_for_baloo_alone():
    texts = offered("f", clauses=False, virtual=False)
    assert "filename" in texts and "folder" not in texts
    assert offered("person", "operator", clauses=False, virtual=False) == []


def test_the_engine_is_asked_each_time():
    """The viewer can change its search engine while it is open."""
    edit = QLineEdit()
    engines = [False, True]
    completer = QueryCompleter(edit, clauses=True, engine=lambda: engines.pop(0))
    edit.setText("cat ")
    completer.show_suggestions()
    assert [s.text for s in completer.suggestions()] == ["AND", "OR"]
    completer.show_suggestions()
    assert "HAVING" in [s.text for s in completer.suggestions()]
    completer.popup.hide()


def test_the_viewer_tells_its_engine(monkeypatch):
    from bagheeraview.core import imagescanner
    monkeypatch.setattr(imagescanner, "HAVE_BAGHEERASEARCH_LIB", True)
    monkeypatch.setattr(imagescanner, "SEARCH_CMD", ["baloosearch6"])
    monkeypatch.setitem(imagescanner.APP_CONFIG, "search_engine", "Baloo")
    assert not imagescanner.uses_bagheera_engine()
    monkeypatch.setitem(imagescanner.APP_CONFIG, "search_engine", "Bagheera")
    assert imagescanner.uses_bagheera_engine()


@pytest.mark.parametrize("key", [Qt.Key_Return, Qt.Key_Enter])
def test_enter_searches_once(field, key):
    """The combo box gave Enter to its field again: two searches."""
    combo, completer, searches = field
    combo.setEditText("cat")
    QTest.keyClick(combo.lineEdit(), key)
    assert searches == ["cat"]


def test_enter_in_a_plain_field_reaches_its_dialog():
    dialog = QDialog()
    edit = QLineEdit(dialog)
    button = QPushButton(dialog)
    button.setDefault(True)
    button.clicked.connect(dialog.accept)
    QueryCompleter(edit, clauses=True)
    dialog.show()
    QTest.keyClick(edit, Qt.Key_Return)
    assert dialog.result() == QDialog.Accepted


@pytest.mark.parametrize("language", ["en", "es", "gl"])
def test_every_date_expression_is_understood(language):
    for template in _DATES[language]:
        expression = template.replace("#7", "#").replace("#3", "#").replace("#", "5")
        parsed = parse_date(expression)
        assert parsed.strip("(").startswith("modified"), expression
        assert "MODIFI" not in parsed, expression


@pytest.mark.parametrize("text, language, expected", [
    ("MODIFIED TO", "en", ["MODIFIED TODAY"]),
    ("cat MODIFIED this w", "en", ["MODIFIED THIS WEEK"]),
    ("cat HAVING MODIFIED LAST M", "en", ["MODIFIED LAST MONTH"]),
    ("MODIFIED LAST 2 ", "en", ["MODIFIED LAST 2 DAYS", "MODIFIED LAST 2 WEEKS",
                                "MODIFIED LAST 2 MONTHS", "MODIFIED LAST 2 YEARS"]),
    ("MODIFIED 10 M", "en", ["MODIFIED 10 MONTHS AGO"]),
    ("MODIFICADO ULT", "es", ["MODIFICADO ÚLTIMOS 7 DÍAS"]),
    ("MODIFICADO LA", "es", ["MODIFICADO LA SEMANA PASADA"]),
    ("MODIFICADO SEMANA ", "es", ["MODIFICADO SEMANA PASADA"]),
    ("MODIFICADO HAI 2 A", "gl", ["MODIFICADO HAI 2 ANOS"]),
    # Written in a language that is not that of the user.
    ("MODIFIED Y", "es", ["MODIFIED YESTERDAY"]),
    ("MODIFICADO HOX", "es", ["MODIFICADO HOXE"]),
    ("NOT MODIFIED TO", "en", []),
    ("tags=MODIFIED TO", "en", []),
    ('"MODIFIED TO', "en", []),
])
def test_date_expressions(text, language, expected):
    assert offered(text, "date", language=language) == expected


def test_date_expressions_are_offered_after_their_first_word():
    assert offered("cat MODIFIED ")[:2] == ["MODIFIED TODAY", "MODIFIED YESTERDAY"]
    assert offered("mod", "date", language="es")[0] == "MODIFICADO HOY"
    # The property comes first.
    assert offered("mod")[0] == "modified"
    assert offered("cat", "date") == offered("MODIFIED ", "date", virtual=False) == []


def test_a_complete_date_expression_is_followed_by_operators():
    assert accept("cat MODIFIED TO|", "MODIFIED TODAY") == "cat MODIFIED TODAY |"
    for text in ("MODIFIED TODAY ", "MODIFIED LAST WEEK ", "MODIFIED LAST 7 DAYS ",
                 "MODIFIED 3 DAYS AGO "):
        assert offered(text)[:3] == ["AND", "OR", "HAVING"]


def test_tab_completes_a_date_in_the_language_of_the_user(field, ui_language):
    ui_language("es")
    combo, completer, searches = field
    type_text(completer, "MODIFICADO ult")
    press(completer, Qt.Key_Tab)
    assert combo.currentText() == "MODIFICADO ÚLTIMOS 7 DÍAS "


def test_the_names_of_the_properties_are_those_of_baloo():
    known = {name.lower() for name in PROPERTY_NAMES.values()} | {
        "tags", "type", "filename", "folder", "rating", "modified",
        "resolution", "usercomment", "person", "musician", "mimetype"}
    assert {name.lower() for name in QUERY_PROPERTIES} <= known
