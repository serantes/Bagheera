"""
Tests for the duplicate graph helpers (transitive ignores and grouping).
"""
from bagheeraview.core.duplicatecache import DuplicateResult
from bagheeraview.core.duplicategroups import (
    find_transitive_ignores, group_pairs, pair_key, primary_score
)


def _dup(a, b, similarity=None, ai_similarity=None, method="hash"):
    """Builds a DuplicateResult between two fake absolute paths."""
    return DuplicateResult(f"/img/{a}", f"/img/{b}", None, False, similarity,
                           0, method, ai_similarity)


def _key(a, b):
    return pair_key(f"/img/{a}", f"/img/{b}")


def _pending(*dups):
    return {pair_key(d.path1, d.path2): d for d in dups}


def test_pair_key_is_order_independent_and_normalized():
    assert pair_key("/img/a", "/img/./b") == pair_key("/img/b", "/img/a")


def test_primary_score_falls_back_to_ai():
    assert primary_score(_dup("a", "b", 92)) == 92
    assert primary_score(_dup("a", "b", None, 96, "ai")) == 96
    assert primary_score(_dup("a", "b")) is None


def test_triangle_is_closed_when_not_more_similar():
    """A-B and B-C ignored -> A-C ignored when it is not closer."""
    ignored = {_key("a", "b"): 95, _key("b", "c"): 93}
    pending = _pending(_dup("a", "c", 91))
    assert find_transitive_ignores(
        pending, ignored, [_key("b", "c")]) == [_key("a", "c")]


def test_triangle_kept_when_candidate_is_more_similar():
    """A pair closer than its evidence is not covered by the decisions."""
    ignored = {_key("a", "b"): 95, _key("b", "c"): 93}
    pending = _pending(_dup("a", "c", 94))
    assert find_transitive_ignores(pending, ignored, [_key("b", "c")]) == []
    assert find_transitive_ignores(
        pending, ignored, [_key("b", "c")], margin=1) == [_key("a", "c")]


def test_exact_duplicate_is_never_deduced():
    """A copy of A next to a crop B must always be shown."""
    ignored = {_key("a", "b"): 100, _key("b", "c"): 100}
    pending = _pending(_dup("a", "c", 100))
    assert find_transitive_ignores(pending, ignored, [_key("b", "c")]) == []


def test_missing_scores_block_deduction():
    ignored = {_key("a", "b"): None, _key("b", "c"): 93}
    pending = _pending(_dup("a", "c", 80))
    assert find_transitive_ignores(pending, ignored, [_key("b", "c")]) == []
    ignored = {_key("a", "b"): 95, _key("b", "c"): 93}
    pending = _pending(_dup("a", "c"))
    assert find_transitive_ignores(pending, ignored, [_key("b", "c")]) == []


def test_one_ignored_side_is_not_enough():
    """Without a second ignored side there is no triangle to close."""
    ignored = {_key("a", "b"): 95}
    pending = _pending(_dup("a", "c", 91), _dup("b", "c", 90))
    assert find_transitive_ignores(pending, ignored, [_key("a", "b")]) == []


def test_deductions_chain_until_stable():
    """A deduced pair is evidence for further deductions."""
    ignored = {_key("a", "b"): 95, _key("b", "c"): 95, _key("c", "d"): 95}
    pending = _pending(_dup("a", "c", 90), _dup("a", "d", 88),
                       _dup("b", "d", 89))
    result = find_transitive_ignores(
        pending, ignored, [_key("a", "b"), _key("b", "c"), _key("c", "d")])
    assert set(result) == {_key("a", "c"), _key("a", "d"), _key("b", "d")}


def test_inputs_are_not_mutated():
    ignored = {_key("a", "b"): 95, _key("b", "c"): 93}
    pending = _pending(_dup("a", "c", 91))
    find_transitive_ignores(pending, ignored, [_key("b", "c")])
    assert len(ignored) == 2 and len(pending) == 1


def test_group_pairs_connected_components_ranked_by_confidence():
    dups = [
        _dup("x", "y", 91),                 # weak, separate group
        _dup("a", "b", 98), _dup("b", "c", 95), _dup("a", "c", 93),
    ]
    ids, info = group_pairs(dups)
    assert ids[1] == ids[2] == ids[3] == 1
    assert ids[0] == 2
    assert info == {1: (3, 3), 2: (2, 1)}


def test_group_pairs_size_cap_keeps_strongest_pairs():
    """A capped chain is split; the bridge pair forms its own group."""
    dups = [_dup("a", "b", 99), _dup("b", "c", 98), _dup("c", "d", 97)]
    ids, info = group_pairs(dups, max_size=2)
    assert len(set(ids)) == 3
    assert all(pairs == 1 for _files, pairs in info.values())

    ids, info = group_pairs(dups, max_size=3)
    assert ids[0] == ids[1]
    assert ids[2] != ids[0]
    assert info[ids[0]] == (3, 2)

    ids, _info = group_pairs(dups, max_size=0)
    assert len(set(ids)) == 1


def test_group_pairs_empty():
    assert group_pairs([]) == ([], {})
