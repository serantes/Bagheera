"""
Bagheera Info: tag information, aliases and entities shared by the suite.

The ``core`` package has no Qt dependency: the store of the information
cards, the tag aliases and the entities (people, groups, albums) found in
the metadata of the files, and the clients of Wikipedia and Wikidata. The
``gui`` package holds the PySide6 widgets that edit them.
"""

__appname__ = "BagheeraInfo"
__version__ = "2.0.0-beta2"
__author__ = "Ignacio Serantes"
__email__ = "kde@aynoa.net"
__license__ = "GPLv3"
__status__ = "Development"
# "Prototype, Development, Alpha, Beta, Production, Stable, Deprecated"

#: How every program of the suite identifies its requests to web services.
USER_AGENT = f"Bagheera/{__version__} (https://github.com/serantes/Bagheera)"

__all__ = ["USER_AGENT", "__version__"]
