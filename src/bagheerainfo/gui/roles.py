"""Item data roles of the tag trees, shared by every application.

The values are those Bagheera Image Viewer has always used, so the viewer's
constants module re-exports them unchanged.
"""
from PySide6.QtCore import Qt

#: Alias nodes: the full tag the alias belongs to.
ALIAS_OF_ROLE = Qt.UserRole + 20
#: True for the node whose name is the tag's real name.
REAL_NAME_ROLE = Qt.UserRole + 21
#: Comparison form of the node text (see aliases.normalize_name).
NORMALIZED_TEXT_ROLE = Qt.UserRole + 22
