"""
The lock for opening the tag information store.

LMDB does not allow opening an environment twice in one process. The searches
open the store to read it and close it again (see
bagheerasearch.tools.alias_tools), and two of them may run at once: one that
was canceled ends in the background while the next one starts. The second one
found the store open and searched without the aliases.

This module is apart from the store, which takes too long to load for a search.
"""
import threading

#: Held while the store is opened, and by a search until it closes it. Under
#: it, ask again whether the store is open (see store.opened_store).
STORE_LOCK = threading.Lock()
