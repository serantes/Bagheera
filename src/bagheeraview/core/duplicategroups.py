"""
Graph helpers for the duplicate manager.

Duplicate detection reports pairs of files, but several files are often
mutually similar (A~B, B~C, C~A). This module treats the pairs as the edges
of an undirected graph whose nodes are file paths and provides two
GUI-independent operations used by ``DuplicateManagerDialog``:

* :func:`find_transitive_ignores` deduces which pending pairs are implied by
  pairs the user already ignored ("Keep Both"): when A-B and B-C are ignored,
  A-C does not need to be asked again, provided it is not more similar than
  the pairs the deduction relies on.
* :func:`group_pairs` clusters the pending pairs into groups of mutually
  similar files so they can be reviewed (and ignored) together.
"""
import collections
import os

from .duplicatecache import duplicate_sort_key

# Hash similarity at or above which a pair is an exact duplicate. Exact pairs
# are never ignored by deduction: the user must always see them.
EXACT_SIMILARITY = 100

# Default maximum number of files in a group. Single-linkage grouping chains
# (A~B~C~...~Z although A and Z look nothing alike), so components are
# capped while they are built.
DEFAULT_MAX_GROUP_SIZE = 20


def pair_key(path1, path2):
    """
    Return the order-independent key of a pair of paths.

    Args:
        path1 (str): First file path.
        path2 (str): Second file path.

    Returns:
        frozenset: The normalized absolute paths of both files.
    """
    return frozenset((_normalize(path1), _normalize(path2)))


def _normalize(path):
    """Return the normalized absolute form of a path."""
    return os.path.abspath(os.path.normpath(path))


def primary_score(dup):
    """
    Return the similarity used to compare a pair with other pairs.

    It matches the value ``DuplicateManagerDialog`` stores for ignored pairs:
    the hash similarity, or the AI similarity for AI-only pairs.

    Args:
        dup: A DuplicateResult-like object.

    Returns:
        float or None: The score, or None when the pair has no score.
    """
    similarity = getattr(dup, "similarity", None)
    if similarity is not None:
        return similarity
    return getattr(dup, "ai_similarity", None)


def is_exact(dup):
    """Return True when the pair is an exact duplicate by hash."""
    similarity = getattr(dup, "similarity", None)
    return similarity is not None and similarity >= EXACT_SIMILARITY


def _can_infer(candidate, evidence1, evidence2, margin):
    """
    Decide whether an ignored triangle side may be deduced.

    The candidate is only ignored when it is not more similar than either of
    the ignored pairs that imply it: a closer pair is not covered by the
    user's previous decisions (e.g. A and C exact copies, B a crop of A).

    Args:
        candidate: The pending DuplicateResult-like object.
        evidence1 (float or None): Score of the first ignored pair.
        evidence2 (float or None): Score of the second ignored pair.
        margin (float): Tolerance added to the weakest evidence.

    Returns:
        bool: True if the candidate can be ignored automatically.
    """
    if is_exact(candidate):
        return False
    score = primary_score(candidate)
    if score is None or evidence1 is None or evidence2 is None:
        return False
    return score <= min(evidence1, evidence2) + margin


def find_transitive_ignores(pending, ignored, new_keys, margin=0):
    """
    Return the pending pairs implied by ignored pairs.

    For every newly ignored pair X-Y, each triangle X-Y-Z whose second side
    is ignored and whose third side is pending is closed by ignoring the
    third side, if :func:`_can_infer` allows it. Deduced pairs are fed back,
    so chains resolve until nothing changes. Only pairs present in
    ``pending`` can be deduced: no new pair is ever made up.

    Args:
        pending (dict): ``pair_key -> DuplicateResult`` of pending pairs.
            Newly ignored pairs must not be in it.
        ignored (dict): ``pair_key -> score`` of every known ignored pair,
            including ``new_keys``.
        new_keys (iterable): Keys of the pairs that were just ignored.
        margin (float, optional): Tolerance of the similarity guard.

    Returns:
        list: The deduced pair keys, in deduction order.
    """
    pending = dict(pending)
    ignored = dict(ignored)
    pending_adj = _adjacency(pending)
    ignored_adj = _adjacency(ignored)
    queue = collections.deque(key for key in new_keys if key in ignored)
    inferred = []

    while queue:
        key = queue.popleft()
        if len(key) != 2:
            continue
        x, y = tuple(key)
        for a, b in ((x, y), (y, x)):
            # Triangle a-b-z: a-b ignored, b-z ignored, a-z pending.
            for z in list(pending_adj.get(a, ())):
                if z == b or z not in ignored_adj.get(b, ()):
                    continue
                candidate_key = frozenset((a, z))
                candidate = pending.get(candidate_key)
                if candidate is None:
                    continue
                if not _can_infer(candidate, ignored[key],
                                  ignored[frozenset((b, z))], margin):
                    continue
                inferred.append(candidate_key)
                del pending[candidate_key]
                pending_adj[a].discard(z)
                pending_adj[z].discard(a)
                ignored[candidate_key] = primary_score(candidate)
                ignored_adj[a].add(z)
                ignored_adj[z].add(a)
                queue.append(candidate_key)
    return inferred


def _adjacency(pairs):
    """Build a ``path -> set of neighbor paths`` map from pair keys."""
    adjacency = collections.defaultdict(set)
    for key in pairs:
        if len(key) == 2:
            a, b = tuple(key)
            adjacency[a].add(b)
            adjacency[b].add(a)
    return adjacency


def group_pairs(duplicates, max_size=DEFAULT_MAX_GROUP_SIZE):
    """
    Cluster pairs into groups of mutually similar files.

    Pairs are merged with a union-find, strongest pairs first, refusing any
    merge that would make a group larger than ``max_size`` files. A pair
    whose files ended up in different groups (a bridge between two capped
    groups) forms a group of its own.

    Groups are numbered from 1, ordered by their most confident pair (the
    same order the dialog uses for pairs).

    Args:
        duplicates (list): DuplicateResult-like objects.
        max_size (int, optional): Maximum files per group; 0 or None means
            no limit.

    Returns:
        tuple: ``(group_ids, group_info)`` where ``group_ids[i]`` is the
        group of ``duplicates[i]`` and ``group_info`` maps each group id to
        a ``(file_count, pair_count)`` tuple.
    """
    parent = {}
    size = {}

    def find(node):
        root = node
        while parent[root] != root:
            root = parent[root]
        while parent[node] != root:
            parent[node], node = root, parent[node]
        return root

    keys = []
    for dup in duplicates:
        a, b = _normalize(dup.path1), _normalize(dup.path2)
        keys.append((a, b))
        for node in (a, b):
            if node not in parent:
                parent[node] = node
                size[node] = 1

    order = sorted(range(len(duplicates)),
                   key=lambda i: duplicate_sort_key(duplicates[i]),
                   reverse=True)
    for i in order:
        root_a, root_b = (find(node) for node in keys[i])
        if root_a == root_b:
            continue
        if max_size and size[root_a] + size[root_b] > max_size:
            continue
        if size[root_a] < size[root_b]:
            root_a, root_b = root_b, root_a
        parent[root_b] = root_a
        size[root_a] += size[root_b]

    # Raw group label per pair: the component root, or the pair itself for
    # bridges. ``order`` visits the strongest pairs first, so numbering
    # labels on first sight ranks groups by their best pair.
    raw_labels = []
    for a, b in keys:
        root_a, root_b = find(a), find(b)
        raw_labels.append(root_a if root_a == root_b else (a, b))

    numbering = {}
    for i in order:
        numbering.setdefault(raw_labels[i], len(numbering) + 1)

    group_ids = [numbering[label] for label in raw_labels]
    files = collections.defaultdict(set)
    pair_counts = collections.Counter()
    for gid, (a, b) in zip(group_ids, keys):
        files[gid].update((a, b))
        pair_counts[gid] += 1
    group_info = {gid: (len(files[gid]), pair_counts[gid])
                  for gid in pair_counts}
    return group_ids, group_info
