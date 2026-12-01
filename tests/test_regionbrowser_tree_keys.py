"""Region tree: keyboard navigation between region types and tags."""
import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QTreeWidget, QVBoxLayout, QWidget

from bagheeraview.core import regionutils
from bagheeraview.core.regionbrowser import RegionTreeWidget

TREE_DATA = {
    "Face": {"total": 5, "unnamed": 1,
             "tags": {"Person": 4, "Person/Ann": 1, "Person/Joe": 3}},
    "Pet": {"total": 1, "unnamed": 0, "tags": {"Pets": 1, "Pets/Rex": 1}},
}
# Region types start expanded and tags collapsed, so the visible nodes are
# Face, Person, Unnamed, Pet and Pets.
FACE = ("Face", None, False)
PERSON = ("Face", "Person", False)
ANN = ("Face", "Person/Ann", False)
JOE = ("Face", "Person/Joe", False)
UNNAMED = ("Face", None, True)
PET = ("Pet", None, False)
PETS = ("Pet", "Pets", False)
REX = ("Pet", "Pets/Rex", False)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def roots(monkeypatch):
    monkeypatch.setattr(
        regionutils, "get_region_roots",
        lambda key, config=None: {"person_tags": ["Person"],
                                  "pet_tags": ["Pets"]}.get(key, []))


class KeyRecorder(QWidget):
    """Parent that records the keys its children leave unhandled."""

    def __init__(self):
        super().__init__()
        self.keys = []

    def keyPressEvent(self, event):
        self.keys.append(event.key())


@pytest.fixture
def widget(qapp):
    parent = KeyRecorder()
    tree_widget = RegionTreeWidget()
    QVBoxLayout(parent).addWidget(tree_widget)
    tree_widget.set_data(TREE_DATA)
    tree_widget.requested = []
    tree_widget.selection_requested.connect(
        lambda selection: tree_widget.requested.append(selection.node_id))
    tree_widget.recorder = parent
    try:
        yield tree_widget
    finally:
        parent.close()
        parent.deleteLater()
        qapp.processEvents()


def press(widget, key, modifiers=Qt.NoModifier):
    QApplication.sendEvent(widget.tree, QKeyEvent(QEvent.KeyPress, key, modifiers))


def current(widget):
    item = widget.tree.currentItem()
    return item.data(0, Qt.UserRole) if item is not None else None


def go_to(widget, node_id):
    widget.tree.setCurrentItem(widget._items[node_id])
    widget.requested.clear()


def test_up_and_down_move_through_the_visible_nodes(widget):
    press(widget, Qt.Key_Down)
    assert current(widget) == FACE
    for expected in (PERSON, UNNAMED, PET, PETS):
        press(widget, Qt.Key_Down)
        assert current(widget) == expected
    press(widget, Qt.Key_Down)
    assert current(widget) == PETS
    press(widget, Qt.Key_Up)
    assert current(widget) == PET
    assert widget.requested == [FACE, PERSON, UNNAMED, PET, PETS, PET]


def test_left_moves_to_the_parent(widget):
    widget._items[PERSON].setExpanded(True)
    go_to(widget, JOE)
    press(widget, Qt.Key_Left)
    assert current(widget) == PERSON
    press(widget, Qt.Key_Left)
    assert current(widget) == FACE
    press(widget, Qt.Key_Left)
    assert current(widget) == FACE
    assert widget._items[PERSON].isExpanded()
    assert widget.requested == [PERSON, FACE]


def test_right_expands_the_node_and_moves_to_its_first_child(widget):
    go_to(widget, PERSON)
    assert not widget._items[PERSON].isExpanded()
    press(widget, Qt.Key_Right)
    assert widget._items[PERSON].isExpanded()
    assert current(widget) == ANN
    # A leaf has no child to move to.
    press(widget, Qt.Key_Right)
    assert current(widget) == ANN
    assert widget.requested == [ANN]


def test_right_skips_the_children_hidden_by_the_search(widget):
    widget.search_input.setText("joe")
    go_to(widget, PERSON)
    press(widget, Qt.Key_Right)
    assert current(widget) == JOE


def test_home_and_end_go_to_the_first_and_last_visible_node(widget):
    go_to(widget, UNNAMED)
    press(widget, Qt.Key_End)
    assert current(widget) == PETS
    widget._items[PETS].setExpanded(True)
    press(widget, Qt.Key_End)
    assert current(widget) == REX
    press(widget, Qt.Key_Home)
    assert current(widget) == FACE
    assert widget.requested == [PETS, REX, FACE]


def test_navigation_keys_never_reach_the_main_window(widget):
    go_to(widget, FACE)
    # Keys with nothing to move to included: Up, Home and Left on the
    # first node, Down on the last one and Right on a leaf.
    for key in (Qt.Key_Up, Qt.Key_Home, Qt.Key_Left, Qt.Key_End,
                Qt.Key_Down, Qt.Key_Right, Qt.Key_Right):
        press(widget, key)
    assert current(widget) == REX
    # Keypad arrows (Num Lock off) are navigation keys too.
    press(widget, Qt.Key_Up, Qt.KeypadModifier)
    assert current(widget) == PETS
    assert widget.recorder.keys == []
    press(widget, Qt.Key_Escape)
    assert widget.recorder.keys == [Qt.Key_Escape]


def test_return_asks_for_the_region_thumbnails(widget):
    requested = []
    widget.thumbnails_requested.connect(lambda: requested.append(True))
    go_to(widget, PERSON)
    press(widget, Qt.Key_Return)
    press(widget, Qt.Key_Enter, Qt.KeypadModifier)
    assert requested == [True, True]
    assert widget.recorder.keys == []


def overrides_shortcut(widget, key, modifiers=Qt.NoModifier):
    """Return whether the widget takes the key before the shortcuts."""
    event = QKeyEvent(QEvent.ShortcutOverride, key, modifiers)
    event.ignore()
    QApplication.sendEvent(widget, event)
    return event.isAccepted()


def test_navigation_keys_win_over_application_shortcuts(widget):
    """Home and End are application shortcuts (first and last image)."""
    for key in (Qt.Key_Home, Qt.Key_End, Qt.Key_Up, Qt.Key_Down,
                Qt.Key_Left, Qt.Key_Right):
        assert overrides_shortcut(widget.tree, key)
    assert not overrides_shortcut(widget.tree, Qt.Key_Delete)
    assert not overrides_shortcut(widget.tree, Qt.Key_End, Qt.ShiftModifier)
    # A plain tree leaves Home and End to the shortcuts.
    assert not overrides_shortcut(QTreeWidget(), Qt.Key_Home)


def test_refresh_keeps_the_scroll_position(qapp):
    """The tree is rebuilt about once a second while regions are read."""
    tags = {f"Person/P{number:03d}": 1 for number in range(200)}
    data = {"Face": {"total": 200, "unnamed": 0,
                     "tags": {"Person": 200, **tags}}}
    tree_widget = RegionTreeWidget()
    tree_widget.resize(300, 300)
    tree_widget.show()
    try:
        tree_widget.set_data(data)
        tree_widget._items[PERSON].setExpanded(True)
        go_to_node = ("Face", "Person/P005", False)
        tree_widget.tree.setCurrentItem(tree_widget._items[go_to_node])
        tree_widget._current_node = go_to_node
        qapp.processEvents()
        scroll_bar = tree_widget.tree.verticalScrollBar()
        assert scroll_bar.maximum() > 120
        scroll_bar.setValue(120)

        tree_widget.set_data(data)
        qapp.processEvents()

        assert scroll_bar.value() == 120
        assert current(tree_widget) == go_to_node
    finally:
        tree_widget.close()
        tree_widget.deleteLater()
        qapp.processEvents()
